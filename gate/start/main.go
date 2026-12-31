// gate-start is the entrypoint of the model-gate image. It checks the host's
// settings, writes llama-swap's configuration from them and becomes llama-swap.
// What the host cannot set is fixed here.
package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
)

// The decoded sound of one upload to whisper-server, at most: about 5 hours
// (whisper/SETTINGS.md).
const whisperMaxDecodedBytes = "600000000"

type programs struct {
	llamaSwap, llamaServer, whisperServer string
	// gigaam-server is a Python program with its own ffmpeg and voice detector.
	python, gigaamServer, gigaamFFmpeg, gigaamVAD string
	startPort                                     int
	// Where the speech engines' directories are made.
	tmp string
	// For the memory check: this program, and what it reads and writes.
	self, meminfo, oomScore string
}

func main() {
	if len(os.Args) > 1 && os.Args[1] == guardMode {
		if runGuard(os.Args[2:]) != nil {
			os.Exit(2) // the line is written already
		}
		return
	}
	if len(os.Args) > 1 && os.Args[1] == stopMode {
		if err := runStop(os.Args[2:]); err != nil {
			fmt.Fprintln(os.Stderr, "gate-start:", err)
			os.Exit(2)
		}
		return
	}
	if len(os.Args) > 1 && os.Args[1] == tmpMode {
		status, err := runOwnTmp(os.Args[2:])
		if err != nil {
			fmt.Fprintln(os.Stderr, "gate-start:", err)
		}
		os.Exit(status)
	}
	var p programs
	// The flags are for the tests; the image uses the defaults.
	settings := flag.String("settings", "/etc/gate/settings.json", "the settings file")
	dir := flag.String("dir", "/tmp/gate", "where the llama-swap configuration is written")
	flag.StringVar(&p.llamaSwap, "llama-swap", "/usr/local/bin/llama-swap", "llama-swap")
	flag.StringVar(&p.llamaServer, "llama-server", "/opt/llama/llama-server", "llama-server")
	flag.StringVar(&p.whisperServer, "whisper-server", "/opt/whisper/whisper-server", "whisper-server")
	flag.StringVar(&p.python, "python", "/usr/bin/python3", "what runs gigaam-server")
	flag.StringVar(&p.gigaamServer, "gigaam-server", "/opt/gigaam/cuda.py", "gigaam-server's start program")
	flag.StringVar(&p.gigaamFFmpeg, "gigaam-ffmpeg", "/opt/gigaam/ffmpeg", "gigaam-server's ffmpeg")
	flag.StringVar(&p.gigaamVAD, "gigaam-vad", "/opt/gigaam/vad.bin", "gigaam-server's voice detector")
	flag.IntVar(&p.startPort, "start-port", 5800, "the first loopback port of the engines")
	flag.StringVar(&p.tmp, "tmp", "/tmp", "where the speech engines' directories are made")
	flag.StringVar(&p.meminfo, "meminfo", "/proc/meminfo", "where MemAvailable is read")
	flag.StringVar(&p.oomScore, "oom-score-adj", "/proc/self/oom_score_adj", "where an engine's score is raised")
	flag.Parse()

	var argv []string
	self, err := os.Executable()
	if err == nil {
		p.self = self
		argv, err = prepare(*settings, *dir, p)
	}
	if err == nil {
		err = syscall.Exec(argv[0], argv, environment(os.Environ(), *dir))
		err = fmt.Errorf("llama-swap: %w", err)
	}
	fmt.Fprintln(os.Stderr, "gate-start:", err)
	os.Exit(2)
}

// environment drops what would change an engine behind the settings' back:
// llama-server takes every flag from LLAMA_ARG_* too.
func environment(env []string, dir string) []string {
	var out []string
	for _, v := range env {
		if strings.HasPrefix(v, "LLAMA_") || strings.HasPrefix(v, "GGML_") || strings.HasPrefix(v, "WHISPER_") {
			continue
		}
		out = append(out, v)
	}
	// The image's user has no home directory to cache in.
	return append(out, "LLAMA_CACHE="+filepath.Join(dir, "cache"))
}

// prepare checks everything and writes the two files; it returns the command.
func prepare(settingsPath, dir string, p programs) ([]string, error) {
	s, err := readSettings(settingsPath)
	if err != nil {
		return nil, err
	}
	for _, m := range s.Models {
		bins := []string{p.llamaServer}
		switch m.Engine {
		case engineWhisper:
			bins = []string{p.whisperServer}
		case engineGigaAM:
			bins = []string{p.python, p.gigaamServer, p.gigaamFFmpeg, p.gigaamVAD}
		}
		for _, bin := range bins {
			if _, err := os.Stat(bin); err != nil {
				return nil, fmt.Errorf("model %s: the program of engine %s is missing", m.Name, m.Engine)
			}
		}
	}
	key, err := readKey("api_key_file", s.APIKeyFile)
	if err != nil {
		return nil, err
	}
	upstreamKey := ""
	if s.UpstreamKeyFile != "" {
		if upstreamKey, err = readKey("upstream_key_file", s.UpstreamKeyFile); err != nil {
			return nil, err
		}
		if upstreamKey == key {
			return nil, errors.New("upstream_key_file: holds the same key as api_key_file")
		}
	}
	if dir, err = filepath.Abs(dir); err != nil {
		return nil, errors.New("the output directory cannot be used")
	}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return nil, fmt.Errorf("output directory: %w", pathless(err))
	}
	// What an earlier run of this container left goes now, not at the first
	// request for the model.
	for i, m := range s.Models {
		if m.Engine == engineLlama {
			continue
		}
		if err := emptyDir(speechDir(p.tmp, i)); err != nil {
			return nil, fmt.Errorf("model %s: its directory for temporary files: %w", m.Name, pathless(err))
		}
	}
	keysPath, confPath := filepath.Join(dir, "keys.yaml"), filepath.Join(dir, "config.yaml")
	if err := writeJSON(keysPath, keysFile(s, key, upstreamKey)); err != nil {
		return nil, err
	}
	logFD := 0
	if s.MinFreeMiB > 0 {
		if logFD, err = logCopy(); err != nil {
			return nil, err
		}
	}
	if err := writeJSON(confPath, config(s, p, keysPath, logFD)); err != nil {
		return nil, err
	}
	return []string{p.llamaSwap, "-config", confPath, "-listen", s.Listen}, nil
}

// JSON is YAML, which is what llama-swap reads.
func writeJSON(path string, v any) error {
	raw, err := json.MarshalIndent(v, "", "  ")
	if err != nil {
		return err
	}
	// A restarted container finds the old files; do not inherit their mode.
	if err := os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
		return fmt.Errorf("output directory: %w", pathless(err))
	}
	if err := os.WriteFile(path, raw, 0o600); err != nil {
		return fmt.Errorf("output directory: %w", pathless(err))
	}
	return nil
}

// keysFile is llama-swap's authFile. A plain apiKeys key may also unload
// models and read logs and requests, so no key is given that way, and no key
// gets the "operator" grant.
func keysFile(s Settings, key, upstreamKey string) any {
	entry := func(name, key string, grants []any) map[string]any {
		sum := sha256.Sum256([]byte(key)) // the written file holds no key
		return map[string]any{"name": name, "key": "sha256:" + hex.EncodeToString(sum[:]), "grants": grants}
	}
	keys := []any{entry("callers", key, []any{"inference", map[string]any{"model": "**"}})}
	if upstreamKey != "" {
		// llama-swap's "upstream" grant is not per model, but a key's model
		// grants are: so this second key names the models it may reach.
		grants := []any{"inference", "upstream"}
		for _, m := range s.Models {
			if m.Upstream {
				grants = append(grants, map[string]any{"model": m.Name})
			}
		}
		keys = append(keys, entry("upstream", upstreamKey, grants))
	}
	return map[string]any{"keys": keys}
}

// command is what llama-swap runs for a model. With minFreeMiB above 0 it is
// this program in front of the engine (guard.go), which checks the memory. A
// speech model has a directory tmp, and this program before all of it
// (owntmp.go); for a llama model tmp is empty.
func command(m Model, p programs, minFreeMiB, logFD int, tmp string) string {
	var args []string
	// Loopback only. ${PORT} is llama-swap's, so it stays unquoted.
	listen := []string{"--host", "127.0.0.1", "--port", "${PORT}"}
	switch m.Engine {
	case engineLlama:
		args = append(append([]string{p.llamaServer}, m.Args...),
			// A GPU or nothing: a device that is not a GPU is an error.
			"--device", "CUDA0", "--n-gpu-layers", "all",
			// Its answers and /props name the model as the settings do, not its
			// file. It splits this value at commas; a name has none.
			"--alias", m.Name,
			// No download, no web page, no look into other requests, and no
			// memory beyond what was measured.
			"--offline", "--no-ui", "--no-slots", "--fit", "off", "--cache-ram", "0")
	case engineWhisper:
		// The limit is what the whisper image sets and would be lost here; the
		// gate's /tmp is sized for it. It comes first, so that a value in the
		// host's arguments holds.
		args = append(append([]string{p.whisperServer, "--max-decoded-bytes", whisperMaxDecodedBytes}, m.Args...),
			"--inference-path", "/v1/audio/transcriptions", "--convert", "--tmp-dir", tmp)
	case engineGigaAM:
		// The server's start program is for CUDA or nothing by itself.
		args = append(append([]string{p.python, p.gigaamServer}, m.Args...),
			"--vad", p.gigaamVAD, "--ffmpeg", p.gigaamFFmpeg)
		listen = []string{"--listen", "127.0.0.1:${PORT}"}
	}
	if minFreeMiB > 0 {
		args = append([]string{p.self, guardMode, "-model", m.Name, "-need-mib", strconv.Itoa(m.MemoryMiB + minFreeMiB),
			"-meminfo", p.meminfo, "-oom-score-adj", p.oomScore, "-log-fd", strconv.Itoa(logFD), "--"}, args...)
	}
	if tmp != "" {
		args = append([]string{p.self, tmpMode, "-dir", tmp, "--"}, args...)
	}
	quoted := make([]string, 0, len(args)+4)
	for _, a := range args {
		quoted = append(quoted, "'"+a+"'")
	}
	return strings.Join(append(quoted, listen...), " ")
}

func config(s Settings, p programs, keysPath string, logFD int) any {
	models := map[string]any{}
	for i, m := range s.Models {
		tmp, stop := "", "'"+p.self+"' "+stopMode+" ${PID}"
		if m.Engine != engineLlama {
			tmp, stop = speechDir(p.tmp, i), stop+" "+tmpMode
		}
		model := map[string]any{
			"cmd":   command(m, p, s.MinFreeMiB, logFD, tmp),
			"proxy": "http://127.0.0.1:${PORT}",
			// In place of llama-swap's own SIGTERM, which at a swap it follows
			// by SIGKILL only after healthCheckTimeout (stop.go).
			"cmdStop": stop,
			"ttl":     0, // a model leaves only to make room
			// Running or waiting; the next one gets 429 with Retry-After.
			"concurrencyLimit": 2,
			"sendLoadingState": false,
		}
		if m.Engine == engineWhisper {
			// The whisper image sets it for its server; here that image's
			// environment is not there.
			model["env"] = []string{"MALLOC_ARENA_MAX=2"}
		}
		models[m.Name] = model
	}
	sets := map[string]string{}
	for i, set := range s.Sets {
		sets[fmt.Sprintf("s%04d", i+1)] = strings.Join(set, " & ")
	}
	logs := "proxy,http"
	if s.LogEngines {
		logs += ",upstream"
	}
	return map[string]any{
		"captureBuffer":      0, // no request or answer is kept
		"logRequests":        false,
		"logToStdout":        logs,
		"globalTTL":          0,
		"sendLoadingState":   false, // no text of llama-swap's inside an answer
		"healthCheckTimeout": s.LoadTimeoutS,
		"maxRequestBodyMB":   s.MaxRequestMiB,
		"startPort":          p.startPort,
		"helpagent":          map[string]any{"disable": true},
		"performance":        map[string]any{"disabled": true},
		"auth": []any{map[string]any{"use": "authFile",
			"settings": map[string]any{"path": keysPath}}},
		"models": models,
		"routing": map[string]any{"router": map[string]any{
			"use":      "matrix",
			"settings": map[string]any{"matrix": map[string]any{"sets": sets}},
		}},
	}
}
