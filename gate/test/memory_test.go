// The memory check before a load ("min_free_mib"), through llama-swap.
package gate

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"
)

// processesOf lists the processes whose command line holds what.
func processesOf(what string) (pids []string) {
	files, _ := filepath.Glob("/proc/[0-9]*/cmdline")
	for _, f := range files {
		if raw, err := os.ReadFile(f); err == nil && strings.Contains(string(raw), what) {
			pids = append(pids, filepath.Base(filepath.Dir(f)))
		}
	}
	return pids
}

// parent is the parent's pid from /proc/<pid>/stat.
func parent(t *testing.T, pid int) int {
	raw, err := os.ReadFile(fmt.Sprintf("/proc/%d/stat", pid))
	if err != nil {
		t.Fatal(err)
	}
	_, after, _ := strings.Cut(string(raw), ") ")
	ppid, err := strconv.Atoi(strings.Fields(after)[1])
	if err != nil {
		t.Fatal(err)
	}
	return ppid
}

// a and c need 100 MiB and 1000 must stay free: 1100. b needs 200: 1200. The
// node has 1150.
func TestMemoryCheck(t *testing.T) {
	g := start(t, opts{loadMS: 100, work: 50, minFreeMiB: 1000, availableMiB: 1150, memoryOfB: 200})
	g.must("a")
	g.must("c")
	// Each engine took the place of the guard: it is a child of llama-swap
	// itself, so llama-swap's signals reach it, and its score is the highest.
	pids := g.alive()
	if len(pids) != 2 {
		t.Fatalf("engines: %v", pids)
	}
	for i, pid := range pids {
		ppid := parent(t, pid)
		// c, the second, is a speech model: the keeper of its directory is
		// llama-swap's child, and the engine is the keeper's.
		if i == 1 {
			ppid = parent(t, ppid)
		}
		if ppid != g.cmd.Process.Pid {
			t.Errorf("engine %d comes from %d, not from llama-swap %d", pid, ppid, g.cmd.Process.Pid)
		}
		if raw, err := os.ReadFile(fmt.Sprintf("/proc/%d/oom_score_adj", pid)); err != nil || strings.TrimSpace(string(raw)) != "1000" {
			t.Errorf("oom_score_adj of engine %d: %q %v", pid, raw, err)
		}
	}

	a := g.ask(context.Background(), "b")
	if a.status != 500 {
		t.Errorf("b without the memory: status %d, want 500", a.status)
	}
	if n := g.count("start", "b"); n != 0 {
		t.Errorf("the engine of b was started %d times", n)
	}
	// "log_engines" is off, and the line is in the gate's log all the same.
	const line = "gate-start: model b: not started: 1200 MiB needed, 1150 MiB available\n"
	if n := strings.Count(g.output(), line); n != 1 {
		t.Errorf("the refusal is %d times in the log, want once", n)
	}
	g.must("a")
	g.must("c")
	g.stop()
	if left := g.alive(); len(left) != 0 {
		t.Errorf("left behind: %v", left)
	}
	t.Logf("memory: b got 500 after %v, never started; a and c answered before and after", a.took.Round(time.Millisecond))
}

// SIGTERM while a guard still waits for memory: nothing is started or left.
func TestMemoryCheckSigterm(t *testing.T) {
	g := start(t, opts{loadMS: 100, work: 50, minFreeMiB: 1000, availableMiB: 10})
	res := make(chan answer, 1)
	go func() { res <- g.ask(context.Background(), "a") }()
	// Only the guard's command line holds the path of this gate's meminfo file
	// behind these flags; llama-swap's names its configuration only.
	guards := func() []string {
		return processesOf("guard\x00-model\x00a\x00-need-mib\x001100\x00-meminfo\x00" + g.dir)
	}
	for deadline := time.Now().Add(10 * time.Second); len(guards()) == 0; time.Sleep(10 * time.Millisecond) {
		if time.Now().After(deadline) {
			t.Fatal("no guard")
		}
	}
	g.stop()
	a := <-res
	if left := guards(); len(left) != 0 {
		t.Errorf("guards left behind: %v", left)
	}
	if n := g.count("start", "a"); n != 0 {
		t.Errorf("an engine was started: %d", n)
	}
	t.Logf("memory: SIGTERM while waiting: the caller got %d %v", a.status, a.err)
}
