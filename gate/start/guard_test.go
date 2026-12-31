package main

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func meminfo(mib string) string {
	return "MemTotal:        8000000 kB\nMemFree:            1000 kB\nMemAvailable:    " + mib + " kB\n"
}

func TestGuard(t *testing.T) {
	// 1500 MiB and 100 MiB.
	const enough, little = "1536000", "102400"
	for name, c := range map[string]struct {
		meminfo string // "": no file
		later   string // written after 300 ms
		wait    time.Duration
		noScore bool
		runs    bool
		says    string
	}{
		"enough":          {meminfo: meminfo(enough), wait: time.Minute, runs: true},
		"exactly":         {meminfo: meminfo("1024000"), runs: true},
		"too little":      {meminfo: meminfo(little), wait: 300 * time.Millisecond, says: "not started: 1000 MiB needed, 100 MiB available"},
		"comes back":      {meminfo: meminfo(little), later: meminfo(enough), wait: time.Minute, runs: true},
		"no file":         {wait: time.Minute, says: "not started: MemAvailable cannot be read"},
		"no such line":    {meminfo: "MemTotal: 8000000 kB\n", wait: time.Minute, says: "not started: MemAvailable cannot be read"},
		"not a number":    {meminfo: meminfo("much"), wait: time.Minute, says: "not started: MemAvailable cannot be read"},
		"score not there": {meminfo: meminfo(enough), noScore: true, runs: true, says: "oom_score_adj cannot be raised: no such file"},
	} {
		t.Run(name, func(t *testing.T) {
			dir := t.TempDir()
			info, score := filepath.Join(dir, "meminfo"), filepath.Join(dir, "oom_score_adj")
			write := func(path, content string) {
				if err := os.WriteFile(path+".new", []byte(content), 0o600); err != nil {
					t.Error(err)
				}
				if err := os.Rename(path+".new", path); err != nil {
					t.Error(err)
				}
			}
			if c.meminfo != "" {
				write(info, c.meminfo)
			}
			if !c.noScore {
				write(score, "0")
			}
			if c.later != "" {
				done := make(chan struct{})
				go func() {
					defer close(done)
					time.Sleep(300 * time.Millisecond)
					write(info, c.later)
				}()
				defer func() { <-done }()
			}
			var log bytes.Buffer
			ran := false
			g := guard{model: "small", needMiB: 1000, meminfo: info, oomScore: score, wait: c.wait, log: &log,
				become: func() error { ran = true; return nil }}
			t0 := time.Now()
			err := g.run()
			if ran != c.runs || (err == nil) != c.runs {
				t.Fatalf("engine started: %v, error: %v", ran, err)
			}
			if !c.runs && time.Since(t0) < c.wait && c.wait < time.Second {
				t.Error("it did not wait")
			}
			got := log.String()
			if c.says == "" && got != "" {
				t.Errorf("said %q", got)
			}
			if c.says != "" && (!strings.HasPrefix(got, "gate-start: model small: "+c.says) || strings.Count(got, "\n") != 1) {
				t.Errorf("said %q, want one line with %q", got, c.says)
			}
			if raw, _ := os.ReadFile(score); !c.noScore && string(raw) != "1000" {
				t.Errorf("score %q", raw)
			}
			if _, err := os.Stat(score); c.noScore && err == nil {
				t.Error("the score file was made")
			}
		})
	}
}

func TestCommand(t *testing.T) {
	m := Model{Name: "small", Engine: engineLlama, Args: []string{"-m", "/models/x.gguf"}, MemoryMiB: 400}
	p := programs{llamaServer: "/opt/llama/llama-server", self: "/usr/local/bin/gate-start",
		meminfo: "/proc/meminfo", oomScore: "/proc/self/oom_score_adj"}
	const engine = "'/opt/llama/llama-server' '-m' '/models/x.gguf' '--device' 'CUDA0' '--n-gpu-layers' 'all' " +
		"'--alias' 'small' '--offline' '--no-ui' '--no-slots' '--fit' 'off' '--cache-ram' '0' --host 127.0.0.1 --port ${PORT}"
	if got := command(m, p, 0, 0, ""); got != engine {
		t.Error("off:", got)
	}
	const before = "'/usr/local/bin/gate-start' 'guard' '-model' 'small' '-need-mib' '1600' '-meminfo' '/proc/meminfo' " +
		"'-oom-score-adj' '/proc/self/oom_score_adj' '-log-fd' '100' '--' "
	if got := command(m, p, 1200, 100, ""); got != before+engine {
		t.Error("on:", got)
	}
	// A speech model: the directory's keeper first, then the guard.
	const keeper = "'/usr/local/bin/gate-start' 'own-tmp' '-dir' '/tmp/speech-2' '--' "
	if got := command(m, p, 1200, 100, "/tmp/speech-2"); got != keeper+before+engine {
		t.Error("speech:", got)
	}
}
