// What the gate does, tried with gate-start, llama-swap as the image builds it
// and stand-in engines, without a GPU. LLAMA_SWAP names the llama-swap binary; run
// gate/test/run.sh to get the pinned one.
package gate

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"io"
	"io/fs"
	"mime/multipart"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"testing"
	"time"
)

var engineBin, startBin string

// Made-up keys.
const (
	key         = "test-key-not-a-secret"
	upstreamKey = "test-upstream-key-not-a-secret"
)

func TestMain(m *testing.M) {
	if os.Getenv("LLAMA_SWAP") == "" {
		fmt.Fprintln(os.Stderr, "set LLAMA_SWAP to the llama-swap binary, or run gate/test/run.sh")
		os.Exit(2)
	}
	dir, err := os.MkdirTemp("", "gate-test")
	if err != nil {
		panic(err)
	}
	engineBin, startBin = filepath.Join(dir, "engine"), filepath.Join(dir, "gate-start")
	for src, bin := range map[string]string{"./engine": engineBin, "../start": startBin} {
		cmd := exec.Command("go", "build", "-p", "4", "-o", bin, ".")
		cmd.Dir = src // each is its own module
		if out, err := cmd.CombinedOutput(); err != nil {
			fmt.Fprintf(os.Stderr, "%s%v\n", out, err)
			os.Exit(1)
		}
	}
	code := m.Run()
	os.RemoveAll(dir)
	os.Exit(code)
}

type opts struct {
	loadMS, work int
	loadTimeoutS int
	loadMSOfB    int  // instead of loadMS
	failB        bool // b ends while it loads
	minFreeMiB   int  // "min_free_mib"; the meminfo file is <dir>/meminfo
	availableMiB int  // what that file says
	memoryOfB    int  // instead of 100
	// c is a gigaam model instead of a whisper one.
	gigaam     bool
	failC      bool // c ends while it loads
	stopMSOfC  int  // c takes this long to go at SIGTERM
	ignoreTerm bool // c does not go at SIGTERM
	// a is a gigaam model too, and then has no "upstream".
	gigaamA bool
	sets    [][]string // instead of a with c, and b alone
}

type gate struct {
	t       *testing.T
	url     string
	dir     string // settings, llama-swap's files and its TMPDIR
	events  string
	logPath string
	cmd     *exec.Cmd
	exited  chan struct{}
}

var nextPorts atomic.Int32

// llama-swap gives its engines startPort, startPort+1 and so on. Each gate of
// the tests gets ten ports of its own, below the range the system hands out.
func enginePorts(t *testing.T) int {
	for range 200 {
		base := 10000 + (os.Getpid()%200)*10 + int(nextPorts.Add(1))*10
		free := true
		for i := range 3 {
			l, err := net.Listen("tcp", "127.0.0.1:"+strconv.Itoa(base+i))
			if err != nil {
				free = false
				break
			}
			l.Close()
		}
		if free {
			return base
		}
	}
	t.Fatal("no free ports")
	return 0
}

func freePort(t *testing.T) int {
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	return l.Addr().(*net.TCPAddr).Port
}

// Three made-up models: a and c may be loaded together, b only alone. a also
// has "upstream"; c is a whisper model. The numbers are examples.
func start(t *testing.T, o opts) *gate {
	t.Helper()
	dir := t.TempDir()
	g := &gate{t: t, dir: dir, events: filepath.Join(dir, "events"),
		logPath: filepath.Join(dir, "gate.log"), exited: make(chan struct{})}
	write := func(name, content string) string {
		path := filepath.Join(dir, name)
		if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
		return path
	}
	models := []any{}
	for _, n := range []string{"a", "b", "c"} {
		does := map[string]any{"Name": n, "Log": g.events, "LoadMS": o.loadMS, "WorkMS": o.work}
		if n == "b" {
			does["FailToLoad"] = o.failB
			if o.loadMSOfB > 0 {
				does["LoadMS"] = o.loadMSOfB
			}
		}
		if n == "c" {
			does["FailToLoad"], does["StopMS"], does["IgnoreTerm"] = o.failC, o.stopMSOfC, o.ignoreTerm
		}
		raw, err := json.Marshal(does)
		if err != nil {
			t.Fatal(err)
		}
		args := []string{"-m", write("model-"+n, string(raw))}
		engine := "llama"
		if n == "c" {
			engine = "whisper"
			if o.gigaam {
				engine, args[0] = "gigaam", "--model"
			}
		}
		memory := 100
		if n == "b" && o.memoryOfB > 0 {
			memory = o.memoryOfB
		}
		if n == "a" && o.gigaamA {
			engine, args[0] = "gigaam", "--model"
		}
		models = append(models, map[string]any{"name": n, "engine": engine, "args": args,
			"memory_mib": memory, "memory_source": "example", "upstream": n == "a" && !o.gigaamA})
	}
	addr := "127.0.0.1:" + strconv.Itoa(freePort(t))
	if o.sets == nil {
		o.sets = [][]string{{"a", "c"}, {"b"}}
	}
	all := map[string]any{
		"listen": addr, "usable_mib": 200, "load_timeout_s": o.loadTimeoutS, "min_free_mib": o.minFreeMiB,
		"api_key_file": write("key", key+"\n"), "models": models, "sets": o.sets,
	}
	if !o.gigaamA {
		all["upstream_key_file"] = write("upstream-key", upstreamKey+"\n")
	}
	settings, err := json.Marshal(all)
	if err != nil {
		t.Fatal(err)
	}
	logFile, err := os.Create(g.logPath)
	if err != nil {
		t.Fatal(err)
	}
	tmp := filepath.Join(dir, "tmp")
	if err := os.Mkdir(tmp, 0o700); err != nil {
		t.Fatal(err)
	}
	g.url = "http://" + addr
	g.cmd = exec.Command(startBin, "-settings", write("settings.json", string(settings)),
		"-dir", filepath.Join(dir, "conf"), "-llama-swap", os.Getenv("LLAMA_SWAP"),
		"-llama-server", engineBin, "-whisper-server", engineBin,
		// The stand-in skips what would be the Python script.
		"-python", engineBin, "-gigaam-server", engineBin, "-gigaam-ffmpeg", engineBin, "-gigaam-vad", engineBin,
		"-meminfo", write("meminfo", fmt.Sprintf("MemAvailable: %d kB\n", o.availableMiB*1024)),
		"-start-port", strconv.Itoa(enginePorts(t)), "-tmp", tmp)
	g.cmd.Env = append(os.Environ(), "TMPDIR="+tmp)
	g.cmd.Stdout, g.cmd.Stderr = logFile, logFile
	if err := g.cmd.Start(); err != nil {
		t.Fatal(err)
	}
	go func() { g.cmd.Wait(); close(g.exited) }()
	t.Cleanup(func() {
		g.stop()
		// Only pids that our own engines wrote down.
		for _, pid := range g.alive() {
			t.Errorf("engine %d still runs after the gate stopped", pid)
			syscall.Kill(pid, syscall.SIGKILL)
		}
		if t.Failed() {
			t.Logf("gate log (end):\n%s", tail(g.output(), 30))
		}
	})
	for deadline := time.Now().Add(10 * time.Second); ; time.Sleep(20 * time.Millisecond) {
		res, err := http.Get(g.url + "/health")
		if err == nil {
			res.Body.Close()
			return g
		}
		if time.Now().After(deadline) {
			t.Fatal("the gate did not start: ", err)
		}
	}
}

func (g *gate) output() string {
	out, err := os.ReadFile(g.logPath)
	if err != nil {
		g.t.Fatal(err)
	}
	return string(out)
}

func tail(s string, n int) string {
	lines := strings.Split(strings.TrimSpace(s), "\n")
	return strings.Join(lines[max(0, len(lines)-n):], "\n")
}

func (g *gate) stop() {
	select {
	case <-g.exited:
		return
	default:
	}
	g.cmd.Process.Signal(syscall.SIGTERM)
	select {
	case <-g.exited:
	case <-time.After(45 * time.Second):
		g.t.Error("the gate did not exit 45 s after SIGTERM")
		g.cmd.Process.Kill()
		<-g.exited
	}
}

type answer struct {
	status     int
	served     string
	pid        int
	path       string
	retryAfter string
	err        error
	took       time.Duration
	sha256     string
	arena      string // the engine's MALLOC_ARENA_MAX
	tmp        string // where the engine's temporary files go
	length     int64  // the Content-Length the engine saw; -1: none
}

func (g *gate) send(ctx context.Context, method, path, token, contentType string, body []byte) answer {
	req, err := http.NewRequestWithContext(ctx, method, g.url+path, bytes.NewReader(body))
	if err != nil {
		g.t.Fatal(err)
	}
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	req.Header.Set("Content-Type", contentType)
	client := &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	t0 := time.Now()
	res, err := client.Do(req)
	if err != nil {
		return answer{err: err, took: time.Since(t0)}
	}
	defer res.Body.Close()
	// The log and metrics streams never end.
	if strings.HasPrefix(res.Header.Get("Content-Type"), "text/event-stream") || strings.HasPrefix(path, "/logs/") {
		return answer{status: res.StatusCode, took: time.Since(t0)}
	}
	raw, err := io.ReadAll(res.Body)
	var out struct {
		Served, Path, SHA256, Arena, Tmp string
		Pid                              int
		Length                           int64
	}
	json.Unmarshal(raw, &out)
	return answer{status: res.StatusCode, served: out.Served, pid: out.Pid, path: out.Path, sha256: out.SHA256,
		arena: out.Arena, tmp: out.Tmp, length: out.Length,
		retryAfter: res.Header.Get("Retry-After"), err: err, took: time.Since(t0)}
}

func (g *gate) ask(ctx context.Context, model string, extra ...string) answer {
	body := fmt.Sprintf(`{"model":%q%s}`, model, strings.Join(extra, ""))
	return g.send(ctx, "POST", "/v1/embeddings", key, "application/json", []byte(body))
}

func (g *gate) must(model string) answer {
	g.t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	a := g.ask(ctx, model)
	if a.err != nil || a.status != 200 || a.served != model {
		g.t.Fatalf("%s: %+v", model, a)
	}
	return a
}

type event struct {
	at         int64
	what, name string
	pid        int
}

func (g *gate) log() (out []event) {
	f, err := os.Open(g.events)
	if err != nil {
		return nil
	}
	defer f.Close()
	for s := bufio.NewScanner(f); s.Scan(); {
		var e event
		if _, err := fmt.Sscan(s.Text(), &e.at, &e.what, &e.name, &e.pid); err == nil {
			out = append(out, e)
		}
	}
	return out
}

func (g *gate) count(what, name string) (n int) {
	for _, e := range g.log() {
		if e.what == what && e.name == name {
			n++
		}
	}
	return n
}

func (g *gate) waitFor(what, name string, n int) {
	g.t.Helper()
	for deadline := time.Now().Add(20 * time.Second); g.count(what, name) < n; time.Sleep(2 * time.Millisecond) {
		if time.Now().After(deadline) {
			g.t.Fatalf("no %d. %q of %s", n, what, name)
		}
	}
}

func (g *gate) alive() (pids []int) {
	for _, e := range g.log() {
		if e.what == "start" && syscall.Kill(e.pid, 0) == nil {
			pids = append(pids, e.pid)
		}
	}
	return pids
}

// noSetsMix reads the log in time order: b never lives while a or c lives.
func (g *gate) noSetsMix() {
	g.t.Helper()
	live := map[int]string{}
	for _, e := range g.log() { // appended in time order
		switch e.what {
		case "start":
			for _, other := range live {
				if (e.name == "b") != (other == "b") {
					g.t.Fatalf("%s started while %s was running", e.name, other)
				}
			}
			live[e.pid] = e.name
		case "term", "die":
			delete(live, e.pid)
		}
	}
}

// a: B is asked while A works.
func TestSwapWhileWorking(t *testing.T) {
	g := start(t, opts{loadMS: 30, work: 80})
	const rounds = 100
	answers := 0
	for i := range rounds {
		first, second := "a", "b"
		if i%2 == 1 {
			first, second = "b", "a"
		}
		begun := g.count("begin", first)
		one := make(chan answer, 1)
		go func() { one <- g.ask(context.Background(), first) }()
		g.waitFor("begin", first, begun+1)
		two := g.ask(context.Background(), second)
		for n, a := range map[string]answer{first: <-one, second: two} {
			if a.err != nil || a.status != 200 || a.served != n {
				t.Fatalf("round %d, %s: %+v", i, n, a)
			}
			answers++
		}
	}
	g.noSetsMix()
	t.Logf("a: %d rounds, %d of %d answers, loads a=%d b=%d", rounds, answers, 2*rounds,
		g.count("start", "a"), g.count("start", "b"))
}

// b1: callers in turns, as agreed: all of A's work ends, then B is asked.
func TestCallersInTurns(t *testing.T) {
	g := start(t, opts{loadMS: 100, work: 200})
	var waits []time.Duration
	for range 3 {
		for _, model := range []string{"a", "b"} {
			waits = append(waits, g.must(model).took.Round(time.Millisecond))
			var wg sync.WaitGroup
			for range 2 {
				wg.Add(1)
				go func() {
					defer wg.Done()
					if a := g.ask(context.Background(), model); a.status != 200 || a.served != model {
						t.Errorf("%s: %+v", model, a)
					}
				}()
			}
			wg.Wait()
		}
	}
	g.noSetsMix()
	t.Logf("b1: wait of the first request after each change of model (load 100 ms, work 200 ms): %v", waits)
}

// held starts a request that stays in the engine until release is called. It
// returns once the engine has it.
func (g *gate) held(model string) (release func() answer) {
	g.t.Helper()
	free := filepath.Join(g.t.TempDir(), "free")
	for deadline := time.Now().Add(20 * time.Second); ; time.Sleep(10 * time.Millisecond) {
		begun := g.count("begin", model)
		res := make(chan answer, 1)
		go func() { res <- g.ask(context.Background(), model, fmt.Sprintf(`,"hold":%q`, free)) }()
		for g.count("begin", model) == begun && len(res) == 0 && time.Now().Before(deadline) {
			time.Sleep(2 * time.Millisecond)
		}
		if len(res) == 0 && g.count("begin", model) > begun {
			return func() answer {
				if err := os.WriteFile(free, nil, 0o600); err != nil {
					g.t.Fatal(err)
				}
				return <-res
			}
		}
		if time.Now().After(deadline) {
			g.t.Fatalf("no place for a held request on %s", model)
		}
		if a := <-res; a.status != 429 {
			g.t.Fatalf("held request on %s: %+v", model, a)
		}
	}
}

// b2: a known limit of llama-swap, kept here on purpose. While A is never
// idle, B waits. A llama-swap that repairs this makes the test fail: then
// change this test, and the limit in gate/README.md and gate/SETTINGS.md.
func TestBusyModelKeepsOtherWaiting(t *testing.T) {
	g := start(t, opts{loadMS: 100})
	last := g.held("a")
	step := func() {
		next := g.held("a")
		if a := last(); a.status != 200 {
			t.Fatalf("stream: %+v", a)
		}
		last = next
		time.Sleep(100 * time.Millisecond)
	}
	step()
	b := make(chan answer, 1)
	go func() { b <- g.ask(context.Background(), "b") }()
	served := 0
	for t0 := time.Now(); time.Since(t0) < 5*time.Second && len(b) == 0; served++ {
		step()
	}
	if len(b) != 0 {
		last()
		t.Fatalf("b2: B was answered while A was kept busy (%+v): llama-swap changed; see the comment above this test", <-b)
	}
	last()
	select {
	case a := <-b:
		if a.status != 200 || a.served != "b" {
			t.Fatalf("b2: after the stream: %+v", a)
		}
		t.Logf("b2: B unanswered for 5 s while %d requests for A were served; answered once the stream stopped", served)
	case <-time.After(20 * time.Second):
		t.Fatal("b2: B not answered after the stream stopped")
	}
}

// c: the queue is full.
func TestQueueFull(t *testing.T) {
	g := start(t, opts{loadMS: 100, work: 1000})
	for _, state := range []string{"while loading", "while working"} {
		res := make(chan answer, 5)
		for range 5 {
			go func() { res <- g.ask(context.Background(), "a") }()
		}
		got := map[int]int{}
		after := map[string]int{}
		for range 5 {
			a := <-res
			got[a.status]++
			if a.status == 429 {
				after[a.retryAfter]++
			}
		}
		t.Logf("c (%s): 5 at once: status counts %v, Retry-After values on 429 %v", state, got, after)
		if got[200] != 2 || got[429] != 3 || after["1"] != 3 {
			t.Error("expected two 200 and three 429 with Retry-After: 1")
		}
	}
}

// d: a working engine dies.
func TestEngineDies(t *testing.T) {
	g := start(t, opts{loadMS: 100, work: 300})
	old, c := g.must("a"), g.must("c")
	dead := g.ask(context.Background(), "a", `,"die":true`)
	if dead.status != 502 {
		t.Fatalf("d: the request on the dead engine: %+v", dead)
	}
	if c2 := g.must("c"); c2.pid != c.pid {
		t.Error("the other engine was restarted")
	}
	if again := g.must("a"); again.pid == old.pid {
		t.Error("same pid after death")
	}
	t.Logf("d: the request on the dead engine got %d; c kept pid %d; a loaded again", dead.status, c.pid)
}

// e: the caller goes away during a change of model.
func TestCallerGoesAway(t *testing.T) {
	g := start(t, opts{loadMS: 400, work: 400})
	g.must("a")
	leave := func(model string, after time.Duration) {
		ctx, cancel := context.WithTimeout(context.Background(), after)
		defer cancel()
		g.ask(ctx, model)
	}
	// llama-swap 287 gives back the places of callers that left only when it
	// has noticed each of them, so a request sent right after can get 429 with
	// Retry-After, though nobody waits any more. A later llama-swap frees them
	// before it refuses (its commit "skip cancelled requests in the swap
	// queue"). A caller that obeys Retry-After is served: so is this one.
	refused := 0
	mustAfterLeaving := func(model string) {
		t.Helper()
		for deadline := time.Now().Add(10 * time.Second); ; time.Sleep(50 * time.Millisecond) {
			a := g.ask(context.Background(), model)
			if a.status == 200 && a.served == model {
				return
			}
			if a.status != 429 || time.Now().After(deadline) {
				t.Fatalf("e: %s after a caller left: %+v", model, a)
			}
			refused++
		}
	}
	const rounds = 10
	for i := range rounds {
		from, to := "a", "b"
		if i%2 == 1 {
			from, to = "b", "a"
		}
		// while the new model loads
		leave(to, 100*time.Millisecond)
		mustAfterLeaving(to)
		mustAfterLeaving(from)
		// while it waits for the working one, with the model's places full
		busy := make(chan answer, 1)
		go func() { busy <- g.ask(context.Background(), from) }()
		var wg sync.WaitGroup
		for range 2 {
			wg.Add(1)
			go func() { defer wg.Done(); leave(to, 100*time.Millisecond) }()
		}
		wg.Wait()
		mustAfterLeaving(to)
		if a := <-busy; a.status != 200 {
			t.Fatalf("round %d: the working request: %+v", i, a)
		}
	}
	g.noSetsMix()
	t.Logf("e: %d rounds, leaving during load and while queued; every next request answered; 429 on the way: %d", rounds, refused)
}

// Every route of llama-swap 287 that is not meant for everybody.
var guarded = func() (out []string) {
	add := func(method string, paths ...string) {
		for _, p := range paths {
			out = append(out, method+" "+p)
		}
	}
	add("POST", "/v1/chat/completions", "/v1/responses", "/v1/completions", "/v1/messages",
		"/v1/messages/count_tokens", "/v1/embeddings", "/reranking", "/rerank", "/v1/rerank",
		"/v1/reranking", "/infill", "/completion", "/v1/audio/speech", "/v1/audio/voices",
		"/v1/images/generations", "/sdapi/v1/txt2img", "/sdapi/v1/img2img", "/v1/systemone",
		"/audioapi/v1/tasks/run", "/v/chat/completions", "/v/embeddings", "/v/rerank",
		"/v1/audio/transcriptions", "/v1/images/edits")
	add("GET", "/v1/models", "/models", "/props?model=a", "/v1/realtime?model=a", "/v1/audio/voices?model=a",
		"/sdapi/v1/loras?model=a")
	return out
}()

// Routes that operate the gate, or reach an engine's own API.
var operator = []string{
	"GET /logs", "GET /logs/stream", "GET /logs/stream/a", "GET /metrics", "GET /unload", "GET /running",
	"POST /api/models/unload", "POST /api/models/unload/a", "POST /api/models/pause", "POST /api/models/resume",
	"POST /api/inflight/1/cancel", "POST /api/peers/x/refresh", "PUT /api/profiles/active", "DELETE /api/captures/1",
	"GET /api/events", "GET /api/events/logs", "GET /api/version", "GET /api/hardware", "GET /api/tailcat",
	"GET /api/peers", "GET /api/profiles", "GET /api/metrics/activity", "GET /api/metrics/stats",
	"GET /api/metrics/overview", "GET /api/metrics/diagnostics", "GET /api/performance", "GET /api/captures/1",
}

var passthrough = []string{
	"GET /upstream/a/props", "POST /upstream/a/embeddings", "GET /upstream/b/props",
	"POST /upstream/b/embeddings", "POST /upstream/c/load", "GET /upstream/a/", "GET /comfyui/x",
	"POST /comfyui/x", "GET /audiocpp/x", "POST /audiocpp/x",
}

// f: without a key, and what each of the two keys may do.
func TestKeys(t *testing.T) {
	g := start(t, opts{loadMS: 50, work: 10})
	do := func(method, path, token string) int {
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		a := g.send(ctx, method, path, token, "application/json", []byte(`{"model":"a"}`))
		if a.status == 0 {
			t.Fatalf("%s %s: %v", method, path, a.err)
		}
		return a.status
	}
	check := func(who, token string, want int, routes []string) {
		for _, r := range routes {
			method, path, _ := strings.Cut(r, " ")
			if s := do(method, path, token); s != want {
				t.Errorf("%s with %s: %d, want %d", r, who, s, want)
			}
		}
	}
	all := append(append(append([]string{"GET /api/ui/session"}, guarded...), operator...), passthrough...)
	check("no key", "", 401, all)
	check("a wrong key", "wrong", 401, all)
	open := []string{}
	for _, path := range []string{"/health", "/wol-health", "/", "/ui", "/ui/", "/favicon.ico", "/upstream", "/api/mcp"} {
		open = append(open, fmt.Sprintf("%s=%d", path, do("GET", path, "")))
	}
	// llama-swap is built without its web page.
	if s := do("GET", "/ui/", ""); s != 404 {
		t.Errorf("GET /ui/: %d, want 404: the web page is built in", s)
	}
	if s := do("POST", "/api/ui/session", ""); s != 403 {
		t.Errorf("POST /api/ui/session without key: %d, want 403", s)
	}
	for _, r := range all {
		method, path, _ := strings.Cut(r, " ")
		if s := do("OPTIONS", path, ""); s >= 500 {
			t.Errorf("OPTIONS %s (%s): %d", path, method, s)
		}
	}
	check("the callers' key", key, 403, operator)
	check("the callers' key", key, 403, passthrough)
	check("the upstream key", upstreamKey, 403, operator)
	check("the upstream key", upstreamKey, 403, []string{"GET /upstream/b/props", "POST /upstream/b/embeddings",
		"POST /upstream/c/load"})
	// The same grant covers these two, but they lead only to models of a
	// reserved name, which gate-start refuses: there is nothing behind them.
	check("the upstream key", upstreamKey, 404, []string{"POST /comfyui/x", "POST /audiocpp/x"})
	if n := len(g.log()); n != 0 {
		t.Errorf("an engine was started by a refused request: %v", g.log())
	}

	// The two requests the upstream key is for reach the engine unchanged.
	for _, r := range []string{"GET /props", "POST /embeddings"} {
		method, path, _ := strings.Cut(r, " ")
		a := g.send(context.Background(), method, "/upstream/a"+path, upstreamKey, "application/json", []byte(`{"content":"x"}`))
		if a.status != 200 || a.served != "a" || a.path != path {
			t.Errorf("%s through /upstream with the upstream key: %+v", r, a)
		}
	}
	// Its other use is asking the models it names, and no more.
	for model, want := range map[string]int{"a": 200, "b": 403, "c": 403} {
		a := g.send(context.Background(), "POST", "/v1/embeddings", upstreamKey, "application/json",
			[]byte(fmt.Sprintf(`{"model":%q}`, model)))
		if a.status != want {
			t.Errorf("/v1 for %s with the upstream key: %d, want %d", model, a.status, want)
		}
	}
	g.must("b")
	g.must("c")
	t.Logf("f: %d method+path pairs: 401 without and with a wrong key; %d operator and %d passthrough pairs: 403 for the callers' key; open without key: %s",
		len(all), len(operator), len(passthrough), strings.Join(open, " "))
}

// g: SIGTERM of the gate stops the engines.
func TestSigterm(t *testing.T) {
	for _, c := range []string{"idle", "working", "loading"} {
		t.Run(c, func(t *testing.T) {
			g := start(t, opts{loadMS: 500, work: 2000})
			res := make(chan answer, 1)
			if c != "loading" {
				g.must("a")
				g.must("c")
			}
			switch c {
			case "working":
				begun := g.count("begin", "a")
				go func() { res <- g.ask(context.Background(), "a") }()
				g.waitFor("begin", "a", begun+1)
			case "loading":
				go func() { res <- g.ask(context.Background(), "a") }()
				g.waitFor("start", "a", 1)
			}
			engines := len(g.alive())
			t0 := time.Now()
			g.stop()
			took := time.Since(t0)
			if left := g.alive(); len(left) != 0 {
				t.Errorf("left behind: %v", left)
			}
			status := "-"
			if c != "idle" {
				a := <-res
				status = fmt.Sprintf("%d %v", a.status, a.err)
			}
			t.Logf("g (%s): %d engines, gate gone after %v, none left; request in flight: %s", c, engines, took.Round(time.Millisecond), status)
		})
	}
}

// A load that fails, and one that takes too long. llama-swap 287 answers 500
// to both, where 502, 503 or 504 would be right: a known limit, see
// gate/README.md. A change of the status fails this test on purpose.
func TestLoadFails(t *testing.T) {
	for _, c := range []struct {
		name string
		o    opts
	}{
		{"the engine exits", opts{failB: true}},
		// 15 s is the shortest limit llama-swap has.
		{"the load takes too long", opts{loadTimeoutS: 15, loadMSOfB: 600000}},
	} {
		t.Run(c.name, func(t *testing.T) {
			t.Parallel()
			g := start(t, c.o)
			a := g.ask(context.Background(), "b")
			if a.status != 500 {
				t.Errorf("status %d, the known one is 500: update the test and the documents", a.status)
			}
			g.must("a")
			if n := len(g.alive()); n != 1 {
				t.Errorf("%d engines alive, want only a", n)
			}
			t.Logf("load: %s: the caller got %d after %v; the gate then answers for a", c.name, a.status, a.took.Round(time.Millisecond))
		})
	}
}

// A recording sent for transcription: it reaches the engine as it was, and no
// copy or line of it stays in the gate.
func TestTranscription(t *testing.T) {
	g := start(t, opts{loadMS: 100, work: 300})
	const marker, fileName = "MARKER-of-the-recording", "name-of-the-caller.ogg"
	// Above 32 MiB llama-swap puts the file of a form on disk while it reads
	// the model's name.
	for _, mib := range []int{30, 40} {
		var body bytes.Buffer
		form := multipart.NewWriter(&body)
		form.WriteField("model", "c")
		file, err := form.CreateFormFile("file", fileName)
		if err != nil {
			t.Fatal(err)
		}
		file.Write(bytes.Repeat([]byte(marker+"\n"), mib<<20/len(marker+"\n")))
		form.Close()
		a := g.send(context.Background(), "POST", "/v1/audio/transcriptions", key, form.FormDataContentType(), body.Bytes())
		if a.status != 200 || a.served != "c" || a.sha256 != fmt.Sprintf("%x", sha256.Sum256(body.Bytes())) {
			t.Fatalf("%d MiB: %+v", mib, a)
		}
		t.Logf("transcription: %d MiB form, model field: 200 from the engine in %v, the same bytes", mib, a.took.Round(time.Millisecond))
	}
	// The form's model name is the only thing that chooses; over the limit of
	// 64 MiB is refused.
	big := append([]byte(`{"model":"c","x":"`), bytes.Repeat([]byte("x"), 65<<20)...)
	if a := g.send(context.Background(), "POST", "/v1/embeddings", key, "application/json", append(big, '"', '}')); a.status != 413 && a.err == nil {
		t.Errorf("65 MiB: status %d, want 413", a.status)
	}
	filepath.WalkDir(g.dir, func(path string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return err
		}
		if strings.HasPrefix(path, filepath.Join(g.dir, "tmp")) {
			t.Error("a file stayed in TMPDIR:", d.Name())
		}
		raw, err := os.ReadFile(path)
		if bytes.Contains(raw, []byte(marker)) || bytes.Contains(raw, []byte(fileName)) {
			t.Error("the recording or its name is in", d.Name())
		}
		return err
	})
	if strings.Contains(g.output(), marker) || strings.Contains(g.output(), fileName) {
		t.Error("the gate logged the recording or its name")
	}
}
