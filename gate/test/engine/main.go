// A stand-in for a model server: it takes time to load and to work, writes what
// happens to it into an event log, and can be told to fail or to die. It is not
// in the image.
package main

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"
)

var (
	name, logPath string
	host, port    = "127.0.0.1", ""
	load, work    time.Duration
	fail          bool
	// How long it takes to go at SIGTERM, and whether it goes at all.
	stopTime   time.Duration
	ignoreTerm bool
)

// What the stand-in does is in its "model file": gate-start passes on only
// flags that a real engine has. Other arguments are skipped.
func parse(args []string) {
	for i := 0; i+1 < len(args); i++ {
		switch args[i] {
		case "-m", "--model":
			raw, err := os.ReadFile(args[i+1])
			if err != nil {
				panic(err)
			}
			var m struct {
				Name, Log      string
				LoadMS, WorkMS int
				FailToLoad     bool
				StopMS         int
				IgnoreTerm     bool
			}
			if err := json.Unmarshal(raw, &m); err != nil {
				panic(err)
			}
			name, logPath, fail = m.Name, m.Log, m.FailToLoad
			load, work = time.Duration(m.LoadMS)*time.Millisecond, time.Duration(m.WorkMS)*time.Millisecond
			stopTime, ignoreTerm = time.Duration(m.StopMS)*time.Millisecond, m.IgnoreTerm
		case "--listen": // gigaam-server's
			var err error
			if host, port, err = net.SplitHostPort(args[i+1]); err != nil {
				panic(err)
			}
		case "--host":
			host = args[i+1]
		case "--port":
			port = args[i+1]
		}
	}
}

// One short write with O_APPEND, so lines of several processes do not mix.
func event(what string) {
	f, err := os.OpenFile(logPath, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600)
	if err != nil {
		panic(err)
	}
	defer f.Close()
	fmt.Fprintf(f, "%d %s %s %d\n", time.Now().UnixNano(), what, name, os.Getpid())
}

func main() {
	parse(os.Args[1:])
	ready := time.Now().Add(load)
	event("start")
	if fail {
		event("die")
		os.Exit(1)
	}

	term := make(chan os.Signal, 1)
	signal.Notify(term, syscall.SIGTERM, syscall.SIGINT)
	go func() {
		<-term
		event("term")
		if ignoreTerm {
			return
		}
		time.Sleep(stopTime)
		if stopTime > 0 {
			event("gone")
		}
		os.Exit(0)
	}()

	http.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		if time.Now().Before(ready) {
			http.Error(w, "loading", http.StatusServiceUnavailable)
			return
		}
		if r.URL.Path == "/health" {
			return
		}
		body, err := io.ReadAll(r.Body)
		if err != nil {
			return
		}
		event("begin")
		time.Sleep(work)
		isJSON := strings.HasPrefix(r.Header.Get("Content-Type"), "application/json")
		var ask struct {
			Hold  string
			Die   bool
			Abort bool
			// Answer 500, then end with this code after ExitAfterMS: what
			// gigaam-server does after an error of its engine.
			Exit, ExitAfterMS int
		}
		if isJSON {
			json.Unmarshal(body, &ask)
		}
		// A test can hold a request here until it makes the named file.
		for ask.Hold != "" && r.Context().Err() == nil {
			if _, err := os.Stat(ask.Hold); err == nil {
				break
			}
			time.Sleep(5 * time.Millisecond)
		}
		if ask.Die {
			event("die")
			os.Exit(3)
		}
		if ask.Abort { // as a failed check inside ggml does
			event("die")
			syscall.Kill(os.Getpid(), syscall.SIGKILL)
			select {}
		}
		if ask.Exit != 0 {
			w.Header().Set("Connection", "close")
			w.Header().Set("Content-Length", "18")
			w.WriteHeader(http.StatusInternalServerError)
			io.WriteString(w, `{"error":"failed"}`)
			w.(http.Flusher).Flush()
			time.Sleep(time.Duration(ask.ExitAfterMS) * time.Millisecond)
			event("die")
			os.Exit(ask.Exit)
		}
		event("end")
		w.Header().Set("Content-Type", "application/json")
		fmt.Fprintf(w, `{"served":%q,"pid":%d,"method":%q,"path":%q,"bytes":%d,"sha256":"%x","arena":%q}`,
			name, os.Getpid(), r.Method, r.URL.Path, len(body), sha256.Sum256(body), os.Getenv("MALLOC_ARENA_MAX"))
	})
	l, err := net.Listen("tcp", net.JoinHostPort(host, port))
	if err != nil {
		event("listen-failed")
		os.Exit(1)
	}
	panic(http.Serve(l, nil))
}
