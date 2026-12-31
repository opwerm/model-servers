// The speech engines' temporary files: each model has a directory of its own,
// which is empty before its engine starts and after it has ended.
package gate

import (
	"bytes"
	"context"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

// speech is the directory of the model at this place in the settings: a is 1,
// b 2, c 3.
func (g *gate) speech(place int) string {
	return filepath.Join(g.dir, "tmp", "speech-"+strconv.Itoa(place))
}

func (g *gate) emptied(dir string) {
	g.t.Helper()
	for deadline := time.Now().Add(5 * time.Second); ; time.Sleep(10 * time.Millisecond) {
		left, err := os.ReadDir(dir)
		if err == nil && len(left) == 0 {
			break
		}
		if time.Now().After(deadline) {
			g.t.Fatalf("%s: %v %v", filepath.Base(dir), left, err)
		}
	}
	if info, err := os.Stat(dir); err != nil || info.Mode().Perm() != 0o700 {
		g.t.Errorf("%s: %v %v", filepath.Base(dir), info, err)
	}
}

// running is false for a process that has gone and for a zombie.
func running(pid int) bool {
	raw, err := os.ReadFile("/proc/" + strconv.Itoa(pid) + "/stat")
	return err == nil && !strings.Contains(string(raw), ") Z ")
}

// One gigaam model decodes while another of its set starts, stops and starts
// again. Each removes what it finds of "its" recordings at both ends.
func TestTwoGigaAMModels(t *testing.T) {
	g := start(t, opts{gigaam: true, gigaamA: true, loadMS: 50, work: 10,
		sets: [][]string{{"a", "c"}, {"a", "b"}}})
	g.must("a")
	release := filepath.Join(g.dir, "release")
	held := make(chan answer, 1)
	go func() {
		held <- g.ask(context.Background(), "a", `,"record":true,"hold":`+strconv.Quote(release))
	}()
	g.waitFor("recorded", "a", 1)
	c := g.must("c") // starts
	g.must("b")      // c stops; a stays
	g.waitFor("term", "c", 1)
	g.must("c") // starts again
	if err := os.WriteFile(release, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	a := <-held
	if a.status != 200 {
		t.Fatalf("a's recording was removed under it: %+v", a)
	}
	if a.tmp != g.speech(1) || c.tmp != g.speech(3) {
		t.Errorf("places for temporary files: a %q, c %q", a.tmp, c.tmp)
	}
	g.emptied(g.speech(1))
	g.emptied(g.speech(3))
}

// However a speech engine ends, nothing of a recording stays: killed by itself
// with an ffmpeg still writing, stopped in the middle, or killed because it did
// not stop.
func TestSpeechTmpLeavesNothing(t *testing.T) {
	for name, gigaam := range map[string]bool{"whisper": false, "gigaam": true} {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			g := start(t, opts{gigaam: gigaam, loadMS: 50, work: 10})
			// What something else left is gone before the engine starts.
			stray := filepath.Join(g.speech(3), "stray")
			if err := os.WriteFile(stray, []byte("x"), 0o600); err != nil {
				t.Fatal(err)
			}
			if a := g.must("c"); a.tmp != g.speech(3) {
				t.Errorf("TMPDIR of the engine: %q", a.tmp)
			}
			if _, err := os.Stat(stray); err == nil {
				t.Error("not emptied before the start")
			}

			dead := g.ask(context.Background(), "c", `,"record":true,"orphan":true,"abort":true`)
			if dead.status != 502 {
				t.Fatalf("the request on the killed engine: %+v", dead)
			}
			// No further request: the files go without one.
			g.emptied(g.speech(3))
			g.noticed(1)
			orphans := 0
			for _, e := range g.log() {
				if e.what != "orphan" {
					continue
				}
				orphans++
				if running(e.pid) {
					t.Error("the engine's child still runs")
					syscall.Kill(e.pid, syscall.SIGKILL)
				}
			}
			if orphans != 1 {
				t.Errorf("%d children, want 1", orphans)
			}

			if a := g.ask(context.Background(), "c", `,"record":true,"leave":true`); a.status != 200 {
				t.Fatalf("%+v", a)
			}
			if left, _ := os.ReadDir(g.speech(3)); len(left) != 1 {
				t.Fatalf("the test left no file: %v", left)
			}
			g.must("b") // c stops
			g.emptied(g.speech(3))
		})
	}
}

// The engine ignores SIGTERM and is killed: the files go all the same.
func TestStuckSpeechTmp(t *testing.T) {
	g := start(t, opts{gigaam: true, loadMS: 50, work: 10, ignoreTerm: true})
	old := g.must("c")
	if a := g.ask(context.Background(), "c", `,"record":true,"leave":true`); a.status != 200 {
		t.Fatalf("%+v", a)
	}
	if left, _ := os.ReadDir(g.speech(3)); len(left) != 1 {
		t.Fatalf("the test left no file: %v", left)
	}
	g.must("b")
	if running(old.pid) {
		t.Error("c still runs")
	}
	g.emptied(g.speech(3))
}

// Too little free memory: a gigaam model is refused as any other.
func TestGigaAMNoMemory(t *testing.T) {
	// c needs 100 MiB and 1000 must stay free. The node has 1050.
	g := start(t, opts{gigaam: true, loadMS: 50, work: 10, minFreeMiB: 1000, availableMiB: 1050})
	if a := g.ask(context.Background(), "c"); a.status != 500 {
		t.Errorf("status %d, want 500", a.status)
	}
	if n := g.count("start", "c"); n != 0 {
		t.Errorf("the engine was started %d times", n)
	}
	const line = "gate-start: model c: not started: 1100 MiB needed, 1050 MiB available\n"
	if !strings.Contains(g.output(), line) {
		t.Error("the refusal is not in the log")
	}
}

// An upload without a Content-Length reaches the engine without one:
// gigaam-server answers 400 to it (the stand-in does not).
func TestUploadWithoutLength(t *testing.T) {
	g := start(t, opts{gigaam: true, loadMS: 50, work: 10})
	form := "--x\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nc\r\n--x--\r\n"
	for _, chunked := range []bool{false, true} {
		var body io.Reader = bytes.NewReader([]byte(form))
		if chunked {
			body = io.NopCloser(body)
		}
		req, err := http.NewRequest("POST", g.url+"/v1/audio/transcriptions", body)
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("Authorization", "Bearer "+key)
		req.Header.Set("Content-Type", "multipart/form-data; boundary=x")
		res, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		raw, _ := io.ReadAll(res.Body)
		res.Body.Close()
		want := `"length":` + strconv.Itoa(len(form))
		if chunked {
			want = `"length":-1`
		}
		if res.StatusCode != 200 || !strings.Contains(string(raw), want) {
			t.Errorf("chunked %v: %d %s, want %s", chunked, res.StatusCode, raw, want)
		}
	}
}
