// What README.md promises a caller about /v1/models and about stopping.
package gate

import (
	"context"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"strings"
	"syscall"
	"testing"
	"time"
)

// statuses is status.value of each model in GET /v1/models, with the callers'
// key.
func (g *gate) statuses() string {
	g.t.Helper()
	req, err := http.NewRequest("GET", g.url+"/v1/models", nil)
	if err != nil {
		g.t.Fatal(err)
	}
	req.Header.Set("Authorization", "Bearer "+key)
	res, err := http.DefaultClient.Do(req)
	if err != nil {
		g.t.Fatal(err)
	}
	defer res.Body.Close()
	raw, err := io.ReadAll(res.Body)
	if err != nil || res.StatusCode != 200 {
		g.t.Fatal(res.Status, err)
	}
	var list struct {
		Data []struct {
			ID     string
			Status struct{ Value string }
		}
	}
	if err := json.Unmarshal(raw, &list); err != nil {
		g.t.Fatal(err)
	}
	by := map[string]string{}
	for _, m := range list.Data {
		by[m.ID] = m.Status.Value
	}
	return "a=" + by["a"] + " b=" + by["b"] + " c=" + by["c"]
}

func TestModelStatus(t *testing.T) {
	g := start(t, opts{loadMS: 1500, work: 10})
	is := func(when, want string) {
		t.Helper()
		if got := g.statuses(); got != want {
			t.Errorf("%s: %s, want %s", when, got, want)
		}
	}
	is("at the start", "a=unloaded b=unloaded c=unloaded")
	res := make(chan answer, 1)
	go func() { res <- g.ask(context.Background(), "a") }()
	g.waitFor("start", "a", 1)
	is("while a loads", "a=loaded b=unloaded c=unloaded")
	if a := <-res; a.status != 200 {
		t.Fatalf("a: %+v", a)
	}
	is("a has answered", "a=loaded b=unloaded c=unloaded")
	g.must("b")
	is("after b took its place", "a=unloaded b=loaded c=unloaded")
}

// At SIGTERM the gate stops listening at once; a running request gets up to
// 30 seconds.
func TestShutdownTime(t *testing.T) {
	for name, finishes := range map[string]bool{"the request ends": true, "the request does not end": false} {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			g := start(t, opts{loadMS: 50, work: 10})
			release := g.held("a")
			t0 := time.Now()
			g.cmd.Process.Signal(syscall.SIGTERM)
			address := strings.TrimPrefix(g.url, "http://")
			for {
				c, err := net.DialTimeout("tcp", address, time.Second)
				if err != nil {
					break
				}
				c.Close()
				if time.Since(t0) > 2*time.Second {
					t.Fatal("still listening 2 s after SIGTERM")
				}
				time.Sleep(20 * time.Millisecond)
			}
			select {
			case <-g.exited:
				t.Fatal("the gate left a running request")
			case <-time.After(3 * time.Second):
			}
			if finishes {
				if a := release(); a.status != 200 {
					t.Errorf("the running request: %+v", a)
				}
			}
			select {
			case <-g.exited:
			case <-time.After(40 * time.Second):
				t.Fatal("the gate is still there")
			}
			took := time.Since(t0)
			if !finishes {
				if a := release(); a.status == 200 {
					t.Errorf("a request that never ended got 200")
				}
				if took < 29*time.Second || took > 37*time.Second {
					t.Errorf("gone after %v, want about 30 s", took)
				}
			}
			t.Logf("shutdown, %s: gone after %v", name, took.Round(time.Millisecond))
		})
	}
}
