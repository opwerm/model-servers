package main

import (
	"encoding/json"
	"os"
	"strings"
	"testing"
)

// gigaamHost has the programs of the gigaam engine and one model of it.
func gigaamHost(t *testing.T) (host, map[string]any) {
	t.Helper()
	h := newHost(t)
	for _, name := range []string{"python3", "cuda.py", "ffmpeg", "vad.bin"} {
		if err := os.WriteFile(h.path(name), []byte("x"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	h.p.python, h.p.gigaamServer = h.path("python3"), h.path("cuda.py")
	h.p.gigaamFFmpeg, h.p.gigaamVAD = h.path("ffmpeg"), h.path("vad.bin")
	s := h.good()
	s["models"] = append(s["models"].([]any), map[string]any{"name": "russian", "engine": "gigaam",
		"args":       args("--model", h.path("model.gguf"), "--threads", "4"),
		"memory_mib": 500, "memory_source": "example"})
	s["sets"] = append(s["sets"].([]any), []any{"russian"})
	return h, s
}

func TestGigaAMCommand(t *testing.T) {
	h, s := gigaamHost(t)
	if _, err := h.prepare(t, marshal(t, s)); err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(h.path("out/config.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	var c struct {
		Models map[string]struct{ Cmd string }
	}
	if err := json.Unmarshal(raw, &c); err != nil {
		t.Fatal(err)
	}
	// The fourth model of the settings.
	want := "'' 'own-tmp' '-dir' '" + h.path("speech-4") + "' '--' " +
		"'" + h.path("python3") + "' '" + h.path("cuda.py") + "' '--model' '" + h.path("model.gguf") +
		"' '--threads' '4' '--vad' '" + h.path("vad.bin") + "' '--ffmpeg' '" + h.path("ffmpeg") +
		"' --listen 127.0.0.1:${PORT}"
	if got := c.Models["russian"].Cmd; got != want {
		t.Errorf("command:\n got %s\nwant %s", got, want)
	}
}

func TestGigaAMRefuses(t *testing.T) {
	h, _ := gigaamHost(t)
	m := h.path("model.gguf")
	// What the image sets, what opens another way in, and flags of the other engines.
	for _, flag := range []string{"--listen", "--vad", "--ffmpeg", "--backend", "-m", "--host", "--port", "--model=x", "--thr", "--tmp-dir", "TMPDIR"} {
		s := h.good()
		model(s, 1)["engine"] = "gigaam"
		model(s, 1)["args"] = args("--model", m, flag, "1")
		if _, err := h.prepare(t, marshal(t, s)); err == nil || !strings.Contains(err.Error(), "model speech: argument") {
			t.Errorf("%s: %v", flag, err)
		}
	}
	_, s := gigaamHost(t)
	model(s, 3)["upstream"] = true
	model(s, 3)["args"] = args("--model", m)
	s["upstream_key_file"] = h.path("upstream-key")
	if _, err := h.prepare(t, marshal(t, s)); err == nil || !strings.Contains(err.Error(), `"upstream" is for llama`) {
		t.Error("upstream:", err)
	}
	for _, missing := range []*string{&h.p.python, &h.p.gigaamServer, &h.p.gigaamFFmpeg, &h.p.gigaamVAD} {
		was := *missing
		*missing = h.path("nothing")
		s := h.good()
		model(s, 1)["engine"] = "gigaam"
		model(s, 1)["args"] = args("--model", m)
		if _, err := h.prepare(t, marshal(t, s)); err == nil || !strings.Contains(err.Error(), "model speech: the program of engine gigaam") {
			t.Error("a missing program:", err)
		}
		*missing = was
	}
}
