package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net"
	"os"
	"regexp"
	"strconv"
	"strings"
)

// Settings is the one file the host writes. SETTINGS.md describes it.
type Settings struct {
	Listen          string     `json:"listen"`
	UsableMiB       int        `json:"usable_mib"`
	MinFreeMiB      int        `json:"min_free_mib"`
	APIKeyFile      string     `json:"api_key_file"`
	UpstreamKeyFile string     `json:"upstream_key_file"`
	LoadTimeoutS    int        `json:"load_timeout_s"`
	MaxRequestMiB   int        `json:"max_request_mib"`
	LogEngines      bool       `json:"log_engines"`
	Models          []Model    `json:"models"`
	Sets            [][]string `json:"sets"`
}

type Model struct {
	Name         string   `json:"name"`
	Engine       string   `json:"engine"`
	Args         []string `json:"args"`
	MemoryMiB    int      `json:"memory_mib"`
	MemorySource string   `json:"memory_source"`
	Upstream     bool     `json:"upstream"`
}

const (
	engineLlama   = "llama"
	engineWhisper = "whisper"
	engineGigaAM  = "gigaam"

	defaultLoadTimeoutS  = 600
	defaultMaxRequestMiB = 64
	maxMiB               = 1 << 24 // keeps the sums far from overflow
)

// A name goes into llama-swap's set language, into paths and into grant
// patterns, where "*", "&" and "/" mean something.
var modelName = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`)

var flagShape = regexp.MustCompile(`^--?[A-Za-z][A-Za-z0-9_-]{0,63}$`)

// What follows a flag.
type follows int

const (
	noValue follows = iota
	oneValue
	aFile    // a file that the engine reads; checked at start
	theModel // the same, and it is the model itself
)

// The flags the host may give, by engine, and nothing else: a new version of an
// engine brings new flags, and some of them read files for a caller, keep
// requests on the disk, call other machines or move work to the processor.
// Another flag is added here after a look at what it does.
var allowedFlags = map[string]map[string]follows{
	engineLlama: merge(
		flags(theModel, "-m", "--model"),
		flags(aFile, "-mm", "--mmproj", "--lora", "--chat-template-file"),
		flags(oneValue,
			"-c", "--ctx-size", "-n", "--predict", "--n-predict", "-b", "--batch-size", "-ub", "--ubatch-size",
			"-np", "--parallel", "-t", "--threads", "-tb", "--threads-batch", "--threads-http", "-to", "--timeout",
			"-fa", "--flash-attn", "-ctk", "--cache-type-k", "-ctv", "--cache-type-v", "-ctxcp", "--ctx-checkpoints",
			"-lm", "--load-mode",
			"--pooling", "--attention", "--embd-normalize",
			"--image-min-tokens", "--image-max-tokens", "--mtmd-batch-max-tokens",
			"--rope-scaling", "--rope-scale", "--rope-freq-base", "--rope-freq-scale", "--yarn-orig-ctx",
			"--yarn-ext-factor", "--yarn-attn-factor", "--yarn-beta-slow", "--yarn-beta-fast",
			"--chat-template", "--chat-template-kwargs",
			"-rea", "--reasoning", "--reasoning-format", "--reasoning-effort", "--reasoning-budget",
			"-s", "--seed", "--temp", "--temperature", "--top-k", "--top-p", "--min-p",
			"--repeat-penalty", "--presence-penalty", "--frequency-penalty"),
		flags(noValue,
			"--embedding", "--embeddings", "--rerank", "--reranking", "--jinja", "--no-jinja", "--swa-full",
			"-kvu", "--kv-unified", "-no-kvu", "--no-kv-unified", "-cb", "--cont-batching", "-nocb", "--no-cont-batching",
			"--context-shift", "--no-context-shift", "--warmup", "--no-warmup", "--cache-prompt", "--no-cache-prompt"),
	),
	engineWhisper: merge(
		flags(theModel, "-m", "--model"),
		flags(aFile, "-vm", "--vad-model"),
		flags(oneValue,
			"-t", "--threads", "-p", "--processors", "-l", "--language", "--prompt",
			"-mc", "--max-context", "-ml", "--max-len", "-bo", "--best-of", "-bs", "--beam-size", "-ac", "--audio-ctx",
			"-wt", "--word-thold", "-et", "--entropy-thold", "-lpt", "--logprob-thold", "-nth", "--no-speech-thold",
			"-dtw", "--dtw",
			"-vt", "--vad-threshold", "-vspd", "--vad-min-speech-duration-ms", "-vsd", "--vad-min-silence-duration-ms",
			"-vmsd", "--vad-max-speech-duration-s", "-vp", "--vad-speech-pad-ms", "-vo", "--vad-samples-overlap",
			// The gate gives one (main.go); the host's, later, is the one that holds.
			"--max-decoded-bytes"),
		flags(noValue,
			"-tr", "--translate", "-di", "--diarize", "-tdrz", "--tinydiarize", "-sow", "--split-on-word",
			"-nf", "--no-fallback", "-nt", "--no-timestamps", "-dl", "--detect-language", "--carry-initial-prompt",
			"-fa", "--flash-attn", "-nfa", "--no-flash-attn", "-sns", "--suppress-nst",
			"-nlp", "--no-language-probabilities", "--vad"),
	),
	// Not --vad and --ffmpeg: the image's own. Not --listen.
	engineGigaAM: merge(
		flags(theModel, "--model"),
		flags(oneValue, "--threads", "--max-bytes", "--max-seconds", "--max-work-seconds", "--read-timeout"),
	),
}

func flags(f follows, names ...string) map[string]follows {
	out := map[string]follows{}
	for _, n := range names {
		out[n] = f
	}
	return out
}

func merge(parts ...map[string]follows) map[string]follows {
	out := map[string]follows{}
	for _, p := range parts {
		for n, f := range p {
			out[n] = f
		}
	}
	return out
}

// readSettings returns errors that name what is wrong and never quote a file.
func readSettings(path string) (Settings, error) {
	var s Settings
	raw, err := os.ReadFile(path)
	if err != nil {
		return s, fmt.Errorf("settings file: %w", pathless(err))
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&s); err != nil {
		var syntax *json.SyntaxError
		var typ *json.UnmarshalTypeError
		switch {
		case errors.As(err, &syntax):
			return s, fmt.Errorf("settings file: not valid JSON at byte %d", syntax.Offset)
		case errors.As(err, &typ):
			return s, fmt.Errorf("settings file: field %q has the wrong type", typ.Field)
		case strings.HasPrefix(err.Error(), "json: unknown field "):
			return s, fmt.Errorf("settings file: unknown field %s", strings.TrimPrefix(err.Error(), "json: unknown field "))
		}
		return s, errors.New("settings file: not valid JSON")
	}
	if _, err := dec.Token(); err != io.EOF {
		return s, errors.New("settings file: something follows the settings")
	}
	if s.LoadTimeoutS == 0 {
		s.LoadTimeoutS = defaultLoadTimeoutS
	}
	if s.MaxRequestMiB == 0 {
		s.MaxRequestMiB = defaultMaxRequestMiB
	}
	return s, s.check()
}

// pathless keeps why a file could not be read, without repeating its path.
func pathless(err error) error {
	var pe *fs.PathError
	if errors.As(err, &pe) {
		return pe.Err
	}
	return err
}

func (s Settings) check() error {
	_, port, err := net.SplitHostPort(s.Listen)
	if n, perr := strconv.Atoi(port); err != nil || perr != nil || n < 1 || n > 65535 {
		return errors.New("listen: want an address like 0.0.0.0:8080")
	}
	if s.UsableMiB <= 0 || s.UsableMiB > maxMiB {
		return errors.New("usable_mib: must be above 0")
	}
	// 0 is no memory check before a load.
	if s.MinFreeMiB < 0 || s.MinFreeMiB > maxMiB {
		return errors.New("min_free_mib: must be 0 or above")
	}
	// llama-swap raises anything below 15 to 15 without a word.
	if s.LoadTimeoutS < 15 || s.LoadTimeoutS > 3600 {
		return errors.New("load_timeout_s: must be from 15 to 3600")
	}
	if s.MaxRequestMiB < 1 || s.MaxRequestMiB > 1024 {
		return errors.New("max_request_mib: must be from 1 to 1024")
	}
	if len(s.Models) == 0 {
		return errors.New("models: none")
	}
	byName := map[string]Model{}
	upstream := false
	for i, m := range s.Models {
		// The two reserved names switch on passthroughs of llama-swap.
		if !modelName.MatchString(m.Name) || m.Name == "comfyui_auto" || m.Name == "audiocpp_auto" {
			return fmt.Errorf("model %d: name is missing or not allowed (letters, digits, dot, dash, underscore)", i+1)
		}
		if _, dup := byName[m.Name]; dup {
			return fmt.Errorf("model %s: two models have this name", m.Name)
		}
		byName[m.Name] = m
		if err := m.check(); err != nil {
			return fmt.Errorf("model %s: %w", m.Name, err)
		}
		upstream = upstream || m.Upstream
	}
	inSet := map[string]bool{}
	for i, set := range s.Sets {
		if len(set) == 0 {
			return fmt.Errorf("set %d: empty", i+1)
		}
		sum, seen := 0, map[string]bool{}
		for _, name := range set {
			m, ok := byName[name]
			switch {
			case !ok && modelName.MatchString(name):
				return fmt.Errorf("set %d: unknown model %s", i+1, name)
			case !ok:
				return fmt.Errorf("set %d: unknown model", i+1)
			case seen[name]:
				return fmt.Errorf("set %d: model %s is in it twice", i+1, name)
			}
			seen[name], inSet[name] = true, true
			if sum += m.MemoryMiB; sum > s.UsableMiB {
				return fmt.Errorf("set %d (%s): its models need more than usable_mib", i+1, strings.Join(set, ", "))
			}
		}
	}
	for _, m := range s.Models {
		if !inSet[m.Name] {
			return fmt.Errorf("model %s: is in no set", m.Name)
		}
	}
	if s.APIKeyFile == "" {
		return errors.New("api_key_file: missing")
	}
	if upstream && s.UpstreamKeyFile == "" {
		return errors.New(`upstream_key_file: missing, and a model has "upstream"`)
	}
	if !upstream && s.UpstreamKeyFile != "" {
		return errors.New(`upstream_key_file: set, but no model has "upstream"`)
	}
	return nil
}

func (m Model) check() error {
	if allowedFlags[m.Engine] == nil {
		return errors.New("engine is not llama, whisper or gigaam")
	}
	if m.MemoryMiB <= 0 || m.MemoryMiB > maxMiB {
		return errors.New("memory_mib must be above 0")
	}
	if strings.TrimSpace(m.MemorySource) == "" {
		return errors.New("memory_source is missing: say how the memory was measured")
	}
	// whisper-server has POST /load, which loads any file it is told to.
	if m.Upstream && m.Engine != engineLlama {
		return errors.New(`"upstream" is for llama models only`)
	}
	for i, arg := range m.Args {
		// llama-swap expands "${...}" and splits the command like a shell; the
		// program quotes with ' and so takes no argument that holds one.
		if strings.ContainsAny(arg, "'$") || strings.IndexFunc(arg, func(r rune) bool { return r < 0x20 || r == 0x7f }) >= 0 {
			return fmt.Errorf("argument %d holds ', $ or a control character", i+1)
		}
	}
	hasModel := false
	for i := 0; i < len(m.Args); i++ {
		flag := m.Args[i]
		what, ok := allowedFlags[m.Engine][flag]
		if !ok {
			// Only what looks like a flag is repeated: it may be a value.
			if !flagShape.MatchString(flag) {
				return fmt.Errorf("argument %d is not a flag", i+1)
			}
			return fmt.Errorf("argument %s is set by the program or not on its list", flag)
		}
		if what == noValue {
			continue
		}
		if i++; i == len(m.Args) {
			return fmt.Errorf("argument %s has no value", flag)
		}
		if what == oneValue {
			// whisper-server reads what it can of a number: 1e9 as 1 and 600MB
			// as 600, and then answers 413 to everything.
			if flag == "--max-decoded-bytes" {
				if n, err := strconv.ParseInt(m.Args[i], 10, 64); err != nil || n <= 0 {
					return fmt.Errorf("argument %s: want a whole number of bytes above 0, without a unit", flag)
				}
			}
			continue
		}
		if info, err := os.Stat(m.Args[i]); err != nil || !info.Mode().IsRegular() || info.Size() == 0 {
			return fmt.Errorf("the file of argument %s is missing or empty", flag)
		}
		hasModel = hasModel || what == theModel
	}
	if !hasModel {
		return errors.New("no --model argument with a file")
	}
	return nil
}

// readKey reads one API key: one word, with blank space around it ignored.
func readKey(field, path string) (string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return "", fmt.Errorf("%s: %w", field, pathless(err))
	}
	key := strings.TrimSpace(string(raw))
	if key == "" {
		return "", fmt.Errorf("%s: the file is empty", field)
	}
	if strings.ContainsAny(key, " \t\r\n") {
		return "", fmt.Errorf("%s: the file must hold one key without spaces", field)
	}
	return key, nil
}
