package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const (
	secret         = "made-up-key-not-a-secret"
	upstreamSecret = "made-up-upstream-key"
)

type host struct {
	dir string
	p   programs
}

func newHost(t *testing.T) host {
	t.Helper()
	dir := t.TempDir()
	for name, content := range map[string]string{
		"key": secret + "\n", "upstream-key": upstreamSecret, "empty": "  \n", "two": "one two",
		"model.gguf": "x", "llama-server": "x", "whisper-server": "x", "zero.gguf": "",
	} {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	return host{dir, programs{llamaSwap: "/usr/local/bin/llama-swap",
		llamaServer: filepath.Join(dir, "llama-server"), whisperServer: filepath.Join(dir, "whisper-server"),
		startPort: 5800, tmp: dir}}
}

func (h host) path(name string) string { return filepath.Join(h.dir, name) }

// Made-up names and numbers, as examples.
func (h host) good() map[string]any {
	model := func(name, engine string, mib int) map[string]any {
		return map[string]any{"name": name, "engine": engine, "args": []any{"-m", h.path("model.gguf")},
			"memory_mib": mib, "memory_source": "example"}
	}
	return map[string]any{
		"listen": "0.0.0.0:8080", "usable_mib": 1000, "api_key_file": h.path("key"),
		"models": []any{model("small", "llama", 400), model("speech", "whisper", 600), model("large", "llama", 1000)},
		"sets":   []any{[]any{"small", "speech"}, []any{"large"}},
	}
}

func (h host) prepare(t *testing.T, raw string) ([]string, error) {
	t.Helper()
	if err := os.WriteFile(h.path("settings.json"), []byte(raw), 0o600); err != nil {
		t.Fatal(err)
	}
	return prepare(h.path("settings.json"), h.path("out"), h.p)
}

func marshal(t *testing.T, v any) string {
	t.Helper()
	raw, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	return string(raw)
}

func model(s map[string]any, i int) map[string]any { return s["models"].([]any)[i].(map[string]any) }

func args(a ...string) []any {
	out := []any{}
	for _, v := range a {
		out = append(out, v)
	}
	return out
}

func TestRefuses(t *testing.T) {
	h := newHost(t)
	m := h.path("model.gguf")
	type change = func(map[string]any)
	cases := map[string]struct {
		do   change
		want string
	}{
		"no memory":         {func(s map[string]any) { delete(model(s, 0), "memory_mib") }, "model small: memory_mib"},
		"negative memory":   {func(s map[string]any) { model(s, 0)["memory_mib"] = -1 }, "model small: memory_mib"},
		"no source":         {func(s map[string]any) { model(s, 0)["memory_source"] = "  " }, "model small: memory_source"},
		"set too big":       {func(s map[string]any) { model(s, 0)["memory_mib"] = 401 }, "set 1 (small, speech)"},
		"in no set":         {func(s map[string]any) { s["sets"] = []any{[]any{"small", "speech"}} }, "model large: is in no set"},
		"unknown in set":    {func(s map[string]any) { s["sets"] = append(s["sets"].([]any), []any{"other"}) }, "set 3: unknown model other"},
		"empty set":         {func(s map[string]any) { s["sets"] = append(s["sets"].([]any), []any{}) }, "set 3: empty"},
		"twice in a set":    {func(s map[string]any) { s["sets"] = []any{[]any{"small", "small"}} }, "is in it twice"},
		"equal names":       {func(s map[string]any) { model(s, 1)["name"] = "small" }, "model small: two models"},
		"bad name":          {func(s map[string]any) { model(s, 0)["name"] = "a&b" }, "model 1: name"},
		"reserved name":     {func(s map[string]any) { model(s, 0)["name"] = "comfyui_auto" }, "model 1: name"},
		"unknown field":     {func(s map[string]any) { s["capture"] = true }, `unknown field "capture"`},
		"unknown in model":  {func(s map[string]any) { model(s, 0)["ttl"] = 1 }, `unknown field "ttl"`},
		"wrong type":        {func(s map[string]any) { s["usable_mib"] = "much" }, `field "usable_mib"`},
		"engine":            {func(s map[string]any) { model(s, 0)["engine"] = "other" }, "model small: engine"},
		"no key file":       {func(s map[string]any) { s["api_key_file"] = h.path("nothing") }, "api_key_file"},
		"empty key":         {func(s map[string]any) { s["api_key_file"] = h.path("empty") }, "api_key_file: the file is empty"},
		"two words":         {func(s map[string]any) { s["api_key_file"] = h.path("two") }, "api_key_file"},
		"no listen":         {func(s map[string]any) { delete(s, "listen") }, "listen"},
		"short timeout":     {func(s map[string]any) { s["load_timeout_s"] = 5 }, "load_timeout_s"},
		"negative free":     {func(s map[string]any) { s["min_free_mib"] = -1 }, "min_free_mib"},
		"no model file":     {func(s map[string]any) { model(s, 0)["args"] = args("-m", h.path("nothing")) }, "model small: the file of argument -m"},
		"empty model file":  {func(s map[string]any) { model(s, 0)["args"] = args("--model", h.path("zero.gguf")) }, "the file of argument --model"},
		"no model argument": {func(s map[string]any) { model(s, 0)["args"] = args("--reranking") }, "no --model argument"},
		"mmproj missing":    {func(s map[string]any) { model(s, 0)["args"] = args("-m", m, "--mmproj", h.path("nothing")) }, "--mmproj"},
		"quote":             {func(s map[string]any) { model(s, 0)["args"] = args("-m", m, "a'b") }, "argument 3"},
		"macro":             {func(s map[string]any) { model(s, 0)["args"] = args("-m", m, "${env.HOME}") }, "argument 3"},
		"upstream no key":   {func(s map[string]any) { model(s, 0)["upstream"] = true }, "upstream_key_file: missing"},
		"key no upstream":   {func(s map[string]any) { s["upstream_key_file"] = h.path("upstream-key") }, "no model has"},
		"same keys":         {func(s map[string]any) { model(s, 0)["upstream"] = true; s["upstream_key_file"] = h.path("key") }, "the same key"},
		"upstream whisper": {func(s map[string]any) {
			model(s, 1)["upstream"] = true
			s["upstream_key_file"] = h.path("upstream-key")
		}, "model speech:"},
	}
	// Some would open a way in, keep requests on the disk or use the processor.
	for _, flag := range []string{"--host", "--port", "--port=1", "--device", "-ngl", "--n-gpu-layers", "--n_gpu_layers",
		"--fit", "--cache-ram", "--no-offline", "--ui", "--no-slots", "--api-key", "--verbose", "-lv", "--metrics",
		"--media-path", "--tools-runtime", "--mcp-servers-config", "--rpc", "--cache-disk", "--no-kv-offload", "-nkvo",
		"-otd", "-hf", "--log-jsonl", "--list-devices", "--ctx_size", "-a", "--alias", "value"} {
		cases["llama "+flag] = struct {
			do   change
			want string
		}{func(s map[string]any) { model(s, 0)["args"] = args("-m", m, flag, "1") }, "model small: argument"}
	}
	for _, flag := range []string{"--host", "--port", "--no-gpu", "-ng", "--device", "--inference-path", "--public", "-pr",
		"--debug-mode", "--convert", "--reranking", "--tmp-dir"} {
		cases["whisper "+flag] = struct {
			do   change
			want string
		}{func(s map[string]any) { model(s, 1)["args"] = args("-m", m, flag, "1") }, "model speech: argument"}
	}
	cases["no value"] = struct {
		do   change
		want string
	}{func(s map[string]any) { model(s, 0)["args"] = args("-m", m, "-c") }, "argument -c has no value"}
	// A value is never read as a flag, nor a flag as a value.
	cases["the model as a value"] = struct {
		do   change
		want string
	}{func(s map[string]any) { model(s, 0)["args"] = args("--chat-template", "-m", m) }, "model small: argument 3 is not a flag"}
	for name, c := range cases {
		s := h.good()
		c.do(s)
		_, err := h.prepare(t, marshal(t, s))
		if err == nil {
			t.Errorf("%s: accepted", name)
			continue
		}
		msg := err.Error()
		if !strings.Contains(msg, c.want) || strings.Contains(msg, "\n") || strings.Contains(msg, secret) {
			t.Errorf("%s: %q, want one line with %q", name, msg, c.want)
		}
	}
	// What is not JSON is not quoted back.
	for _, raw := range []string{secret, "{" + secret, marshal(t, h.good()) + secret, ""} {
		if _, err := h.prepare(t, raw); err == nil || strings.Contains(err.Error(), "made") {
			t.Errorf("not JSON: %v", err)
		}
	}
	h.p.whisperServer = h.path("nothing")
	if _, err := h.prepare(t, marshal(t, h.good())); err == nil || !strings.Contains(err.Error(), "model speech: the program") {
		t.Error("a missing engine:", err)
	}
}

// whisper-server takes the last value of a flag, so the host's comes after the
// gate's.
func TestHostsDecodedLimit(t *testing.T) {
	h := newHost(t)
	s := h.good()
	model(s, 1)["args"] = args("-m", h.path("model.gguf"), "--max-decoded-bytes", "900000000")
	if _, err := h.prepare(t, marshal(t, s)); err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(h.path("out/config.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	gates := strings.Index(string(raw), "'--max-decoded-bytes' '600000000'")
	hosts := strings.Index(string(raw), "'--max-decoded-bytes' '900000000'")
	if gates < 0 || hosts < gates {
		t.Error("the host's value does not come after the gate's:", gates, hosts)
	}
}

// whisper-server would read 1e9 as 1 and 600MB as 600.
func TestDecodedLimitRefused(t *testing.T) {
	h := newHost(t)
	for _, value := range []string{"0", "-1", "abc", "1e9", "600MB", "99999999999999999999", ""} {
		s := h.good()
		model(s, 1)["args"] = args("-m", h.path("model.gguf"), "--max-decoded-bytes", value)
		_, err := h.prepare(t, marshal(t, s))
		const want = "model speech: argument --max-decoded-bytes: want a whole number of bytes above 0"
		if err == nil || !strings.Contains(err.Error(), want) || strings.Contains(err.Error(), "\n") {
			t.Errorf("%q: %v", value, err)
		}
	}
}

func TestWrites(t *testing.T) {
	h := newHost(t)
	s := h.good()
	model(s, 2)["upstream"] = true
	model(s, 2)["args"] = args("-m", h.path("model.gguf"), "--seed", "-1", "--reranking", "-np", "1", "--reasoning", "off")
	s["upstream_key_file"] = h.path("upstream-key")
	h.p.self = "/usr/local/bin/gate-start"
	argv, err := h.prepare(t, marshal(t, s))
	if err != nil {
		t.Fatal(err)
	}
	conf, keys := h.path("out/config.yaml"), h.path("out/keys.yaml")
	if got := strings.Join(argv, " "); got != "/usr/local/bin/llama-swap -config "+conf+" -listen 0.0.0.0:8080" {
		t.Error("command:", got)
	}
	read := func(path string) (map[string]any, string) {
		info, err := os.Stat(path)
		if err != nil || info.Mode().Perm() != 0o600 {
			t.Fatal(path, "is not a 0600 file")
		}
		raw, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		if strings.Contains(string(raw), secret) || strings.Contains(string(raw), upstreamSecret) {
			t.Error(path, "holds a key")
		}
		var v map[string]any
		if err := json.Unmarshal(raw, &v); err != nil {
			t.Fatal(err)
		}
		return v, string(raw)
	}
	c, _ := read(conf)
	for field, want := range map[string]any{"captureBuffer": 0.0, "globalTTL": 0.0, "sendLoadingState": false,
		"logRequests": false, "logToStdout": "proxy,http", "healthCheckTimeout": 600.0, "maxRequestBodyMB": 64.0} {
		if c[field] != want {
			t.Errorf("%s is %v, want %v", field, c[field], want)
		}
	}
	for name, m := range c["models"].(map[string]any) {
		m := m.(map[string]any)
		cmd := m["cmd"].(string)
		want := []string{"--host 127.0.0.1 --port ${PORT}"}
		if name == "speech" {
			// The second model of the settings.
			want = append(want, "'/usr/local/bin/gate-start' 'own-tmp' '-dir' '"+h.path("speech-2")+"' '--' ",
				"'--inference-path' '/v1/audio/transcriptions' '--convert' '--tmp-dir' '"+h.path("speech-2")+"'",
				"'"+h.path("whisper-server")+"' '--max-decoded-bytes' '600000000' '")
		} else {
			want = append(want, "'--device' 'CUDA0' '--n-gpu-layers' 'all' '--alias' '"+name+
				"' '--offline' '--no-ui' '--no-slots' '--fit' 'off' '--cache-ram' '0'")
		}
		for _, w := range want {
			if !strings.Contains(cmd, w) {
				t.Errorf("%s: no %q in %s", name, w, cmd)
			}
		}
		if m["concurrencyLimit"] != 2.0 || m["ttl"] != 0.0 {
			t.Error(name, m)
		}
		wantStop := "'/usr/local/bin/gate-start' stop-engine ${PID}"
		if name == "speech" {
			wantStop += " own-tmp"
		}
		if m["cmdStop"] != wantStop {
			t.Error(name, "cmdStop:", m["cmdStop"])
		}
		wantEnv := "null"
		if name == "speech" {
			wantEnv = `["MALLOC_ARENA_MAX=2"]`
		}
		if env := marshal(t, m["env"]); env != wantEnv {
			t.Error(name, "env:", env)
		}
	}
	k, raw := read(keys)
	got := marshal(t, k["keys"].([]any)[0].(map[string]any)["grants"]) + marshal(t, k["keys"].([]any)[1].(map[string]any)["grants"])
	want := `["inference",{"model":"**"}]["inference","upstream",{"model":"large"}]`
	if got != want || strings.Contains(raw, "operator") {
		t.Error("grants:", got)
	}
	// A second start writes over the first.
	if _, err := h.prepare(t, marshal(t, s)); err != nil {
		t.Error(err)
	}
}

func TestEnvironment(t *testing.T) {
	got := strings.Join(environment([]string{"PATH=/bin", "LLAMA_ARG_N_GPU_LAYERS=0", "GGML_X=1", "WHISPER_Y=1"}, "/tmp/gate"), " ")
	if got != "PATH=/bin LLAMA_CACHE=/tmp/gate/cache" {
		t.Error(got)
	}
}
