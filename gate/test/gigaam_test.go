// The gigaam engine behind the gate: c is a gigaam model here. It may be loaded
// with a, never with b.
package gate

import (
	"context"
	"strings"
	"syscall"
	"testing"
	"time"
)

// at is when the n-th such event was.
func (g *gate) at(what, name string, n int) time.Time {
	g.t.Helper()
	for _, e := range g.log() {
		if e.what == what && e.name == name {
			if n--; n == 0 {
				return time.Unix(0, e.at)
			}
		}
	}
	g.t.Fatalf("no %q of %s", what, name)
	return time.Time{}
}

// noticed waits until llama-swap has seen the n-th engine that ended by itself.
// For a speech model that is when the keeper of its directory has ended too,
// after it emptied the directory; a request before that can get 502.
func (g *gate) noticed(n int) {
	g.t.Helper()
	for deadline := time.Now().Add(20 * time.Second); strings.Count(g.output(), "upstream process exited unexpectedly") < n; time.Sleep(5 * time.Millisecond) {
		if time.Now().After(deadline) {
			g.t.Fatal("llama-swap did not see the engine end")
		}
	}
}

// stays fails when c is started again with nobody asking: no loop.
func (g *gate) stays(starts int) {
	g.t.Helper()
	time.Sleep(1500 * time.Millisecond)
	if n := g.count("start", "c"); n != starts {
		g.t.Errorf("c was started %d times, want %d", n, starts)
	}
}

// The next model starts only when the process of the gigaam engine has ended:
// with it goes its memory.
func TestGigaAMGoneBeforeNext(t *testing.T) {
	g := start(t, opts{gigaam: true, loadMS: 50, work: 10, stopMSOfC: 1000})
	old := g.must("c")
	g.must("b")
	if gone, next := g.at("gone", "c", 1), g.at("start", "b", 1); next.Before(gone) {
		t.Errorf("b started %v before c had ended", gone.Sub(next))
	}
	if syscall.Kill(old.pid, 0) == nil {
		t.Error("c still runs")
	}
	t.Logf("gigaam: b started %v after c's process ended", g.at("start", "b", 1).Sub(g.at("gone", "c", 1)).Round(time.Millisecond))
}

// An engine that does not go at SIGTERM is killed after 10 s by the model's
// "cmdStop", and only then does the next one start. "load_timeout_s" is the
// default here, ten minutes: llama-swap 287 alone would wait that long. With
// and without the memory check, which changes what llama-swap starts.
func TestGigaAMStuckIsKilled(t *testing.T) {
	for name, minFree := range map[string]int{"plain": 0, "memory check": 1} {
		t.Run(name, func(t *testing.T) {
			t.Parallel()
			g := start(t, opts{gigaam: true, loadMS: 50, work: 10, ignoreTerm: true,
				minFreeMiB: minFree, availableMiB: 1000})
			old := g.must("c")
			g.must("b")
			took := g.at("start", "b", 1).Sub(g.at("term", "c", 1))
			if took < 9*time.Second || took > 15*time.Second {
				t.Errorf("b started %v after SIGTERM of c, want about 10 s", took)
			}
			if syscall.Kill(old.pid, 0) == nil {
				t.Error("c still runs")
			}
			t.Logf("gigaam: stuck engine: killed, and b started %v after SIGTERM", took.Round(time.Millisecond))
		})
	}
}

// The whisper image's MALLOC_ARENA_MAX reaches a whisper engine, also through
// the memory check, and no other engine.
func TestWhisperEnvironment(t *testing.T) {
	t.Setenv("MALLOC_ARENA_MAX", "")
	for _, minFree := range []int{0, 1} {
		g := start(t, opts{loadMS: 30, work: 10, minFreeMiB: minFree, availableMiB: 1000})
		if c, a := g.must("c"), g.must("a"); c.arena != "2" || a.arena != "" {
			t.Errorf("min_free_mib %d: MALLOC_ARENA_MAX is %q for whisper and %q for llama", minFree, c.arena, a.arena)
		}
	}
}

// After an error of its engine gigaam-server answers 500 and ends with 70. The
// next request starts it again, once.
func TestGigaAMExit70(t *testing.T) {
	g := start(t, opts{gigaam: true, loadMS: 100, work: 50})
	a, old := g.must("a"), g.must("c")
	if bad := g.ask(context.Background(), "c", `,"exit":70`); bad.status != 500 {
		t.Fatalf("the failed request: %+v", bad)
	}
	g.waitFor("die", "c", 1)
	time.Sleep(200 * time.Millisecond)
	g.stays(1)
	if again := g.must("c"); again.pid == old.pid {
		t.Error("same pid")
	}
	if g.must("a").pid != a.pid {
		t.Error("the other engine was restarted")
	}
	g.stays(2)
}

// Between the answer and the end of the process llama-swap still takes the
// engine for ready, and a request in that time goes to it: gigaam-server
// answers 503 (gigaam/test_cuda.py), the stand-in here answers as ever. Once
// the process has ended, the next one starts it again.
func TestGigaAMAskedWhileEnding(t *testing.T) {
	g := start(t, opts{gigaam: true, loadMS: 100, work: 50})
	old := g.must("c")
	if bad := g.ask(context.Background(), "c", `,"exit":70,"exitAfterMS":1500`); bad.status != 500 {
		t.Fatalf("the failed request: %+v", bad)
	}
	between := g.ask(context.Background(), "c")
	g.waitFor("die", "c", 1)
	g.noticed(1)
	if again := g.must("c"); again.pid == old.pid {
		t.Error("same pid")
	}
	g.stays(2)
	t.Logf("gigaam: asked while it was ending: %d after %v (%v)", between.status, between.took.Round(time.Millisecond), between.err)
}

// A crash inside ggml: the process is gone in the middle of a request.
func TestGigaAMCrash(t *testing.T) {
	g := start(t, opts{gigaam: true, loadMS: 100, work: 50})
	old := g.must("c")
	if dead := g.ask(context.Background(), "c", `,"abort":true`); dead.status != 502 {
		t.Fatalf("the request on the dead engine: %+v", dead)
	}
	g.stays(1)
	if again := g.must("c"); again.pid == old.pid {
		t.Error("same pid")
	}
	g.stays(2)
}

// What the server does without a graphics chip: it ends while it loads. Each
// request gets an error soon, and one try.
func TestGigaAMDoesNotStart(t *testing.T) {
	g := start(t, opts{gigaam: true, loadMS: 100, work: 50, failC: true})
	for i := 1; i <= 2; i++ {
		ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
		defer cancel()
		a := g.ask(ctx, "c")
		if a.status != 500 || a.took > 10*time.Second {
			t.Fatalf("request %d: %+v", i, a)
		}
		g.stays(i)
	}
	g.must("a")
	if !strings.Contains(g.output(), "starting c failed") {
		t.Error("the gate's log does not name the model")
	}
}
