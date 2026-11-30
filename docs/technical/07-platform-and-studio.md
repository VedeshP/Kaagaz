# 7. Government platform and Studio

## Platform (`govapi/`)
SQLite, one connection per call. Tables: `services` (latest version, status, original YAML), `service_versions`,
`applications`, `certificates`, `precheck_events`.

**Registry.** An upload is parsed (YAML or JSON), validated by `RuleSpec`, compared with the stored version, and saved as
`created`, `updated` (version + 1) or `unchanged`. New services start as drafts; only published ones become tools. The
original YAML text is kept, comments included.

**Applications.** Status `submitted`, `under_review`, `approved`, `rejected` (a reason is required), each step in the
history. Approving a service with `issues_certificate` creates a certificate that can then be pulled through the
e-District mock, which closes the loop for prerequisites.

**Analytics.** The MCP server reports each distinct precheck once: codes and reasons, no personal data.

**Mocks**, labelled as such in the API docs:

| Mock | Faithful to | Assumed |
|---|---|---|
| e-District UP certificate pull | published API Setu OpenAPI: routes, bodies, headers, error codes | `format=json` extension |
| SARAL / UMANG | paths | field names (`mock_shape: assumed`) |
| NIC strict-name-match | path, headers, body, response | the score comes from our engine |

## Studio (`govapi/static/console/`)
| File | Role |
|---|---|
| `studio.js` | files, validation, publish, live events, inspector, tool tester |
| `canvas.js` | the flow: layout, pan, zoom, drag, edges, pulses |
| `pages.js` | applications and insights |
| `util.js` | DOM builder (text is never inserted as HTML), API calls |
| `vendor/` | Monaco 0.52.2 trimmed to YAML, the `yaml` library |

**Code and flow are the same document.** The YAML text in the Monaco model is the only state. Every change reparses it
and redraws the canvas. A form edit changes the YAML *document tree* and writes it back as one undoable edit, so comments
and formatting elsewhere survive.

**Errors with lines.** The text is posted to `/services/specs/validate`; each error path such as `checks.0.docs` is looked
up in the YAML tree to get its range, and becomes an editor marker, a red item on the canvas and a row in Problems.

**The demo run.** A dropped or chosen file is opened, then published. The clock starts at publish and stops when the
fifth `tool_registered` event arrives, so the number shown is measured. The five tools are then revealed one by one so
the eye can follow; the reveal is not part of the time. Several files are queued.

**Live events** reach the browser through govapi (`/studio/live/*`), so the page has one origin. After a reconnect
the state is reloaded.

**Reset** deletes all services and seeds again at version 1. The MCP server sees that as removals.

## Site and assistant (`web/`)
Plain HTML, CSS and ES modules served by the agent. Hindi and English texts sit side by side in the markup. Text uses Anek
Devanagari with corrected vertical metrics (`ascent-override`), because the font's own place text too high in buttons.
`app.js` renders one component per event type; the events are listed in [FRONTEND_API.md](../FRONTEND_API.md).
