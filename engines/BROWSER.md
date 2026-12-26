# Resilient fast browser over CDP

Use this local reader when Chromium startup consumes too much RAM or a static reader misses JS hydration. On macOS or Linux, provide Python 3.11+, the installed wheel, blood-browser at `~/.local/bin/blood-browser` and Chromium or Google Chrome. Optional absolute executable paths are `BLOOD_BROWSER` and `CHROMIUM_BINARY`. The package never downloads a browser.

Run the offline comparison from the installed CLI.

```sh
echo '{"engine":"resilient-fast-browser-cdp"}' | capability-engines benchmark
```

Each browser starts with a new profile and receives the same HTML through a private DevTools pipe. All six reads must reproduce the complete expected text. The report compares three cold-start medians per browser, alternating launch order. Latency runs from launch through text extraction and excludes teardown. RSS is the process-tree snapshot from `ps` immediately after extraction in KiB. Shared pages can count more than once. Signed dispatch trials separately compare route choices against a fast-only control. Those receipts make no claim about memory, speed or a customer's site.

On a macOS arm64 run with blood-browser 0.1.1 and Chrome 159, the median was 20.857 ms and 25,104 KiB tree RSS for the fast path versus 599.855 ms and 819,248 KiB for Chrome. All six reads matched. These numbers describe one offline document on one machine. Recheck before routing a workload.

## Read a local app

Choose an exact, trusted loopback URL at process launch. Serve a self-contained HTML document there, with inline scripts and styles when needed. The same pin applies to the local MCP tool.

```sh
export CAPABILITY_BROWSER_URL=http://127.0.0.1:8080/report
echo '{"url":"http://127.0.0.1:8080/report","contains":"Ready"}' | capability-engines resilient-fast-browser-cdp
```

Python fetches the approved URL without redirects, credentials or ambient cookies. HTTPS uses the host trust store and always routes to Chromium. Static HTTP snapshots take the lightweight path. JS, rich markup, explicit `"requires_js":true`, a missing fast binary or an unmet text condition trigger Chromium. Use `contains` to wait for a meaningful post-hydration marker. Results include up to 65,536 text characters and the browser used.

The browser renders an offline snapshot capped at 256 KiB. CSP blocks network-loaded scripts, images and API requests. Multi-page interactions, external origins and apps requiring live subresources are outside this reader's scope. Only pin trusted content. Never feed it credentials or payment pages. The public routing exercise and offline benchmark require no URL pin and make no site requests.
