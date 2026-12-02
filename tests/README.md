# Running the tests

```sh
uv sync --locked
uv run --locked pytest
```

The default run opens no hardware. Unit tests use fake VISA resources; integration
tests connect a fresh `VirtualSR830` for each test, including registers and real
simulated acquisition. No hardware is opened without an explicit resource.

## Layout

| Location | Purpose |
| --- | --- |
| `unit/test_connection.py` | Initialization, cleanup, reconnection, connection framing, and guarded I/O |
| `unit/test_settings.py` | One literal wire contract per setting and representative response parsing |
| `unit/test_enums.py` | Enum type safety, SNAP serialization, and representative register contracts |
| `unit/test_validation.py` | Invalid public arguments and strict integer protocol fields |
| `unit/test_buffers.py` | All trace formats, range checks, pause/resume, and framing recovery |
| `unit/test_fast_transfer.py` | FAST decoding, lifecycle guards, and failure cleanup |
| `unit/test_waiting.py` | Completion polling, manual slope-based settling delay and wait, and VISA error propagation |
| `unit/test_simulation.py` | Deterministic filters, signals, setups, registers, acquisition, and streaming |
| `unit/test_logging.py` | Library logging policy, warnings, and error decoding |
| `unit/test_instrument_fixtures.py` | Backend selection, option forwarding, failures, restoration, and reconnect gap with fake VISA |
| `unit/test_api_parity.py` | Virtual public names, member kinds, and signatures match the hardware driver |
| `integration/test_settings.py` | Setting, harmonic, interface, display, expansion, and auxiliary-output round trips |
| `integration/test_measurements.py` | Identification and finite public measurement results |
| `integration/test_buffers.py` | Timed and triggered acquisition/readout, and FAST streaming or its RS232 rejection |
| `integration/test_status.py` | Register masks and bits, clear-on-read, `*CLS`, and serial polling on both backends |
| `integration/test_setups.py` | Setup save/recall in buffer 9 and opt-in reset with recall |
| `integration/test_auto.py` | Auto functions, completion/settling waits, and synchronous-filter activity |
| `conftest.py` | CLI options and integration fixtures |
| `unit/conftest.py` | Unit-test mocks |
| `support.py`, `cases.py` | Shared helpers and test data |

Tests use pytest functions, fixtures, parametrization, and plain assertions.
`unittest.mock` is retained for fake VISA calls; there are no unittest test classes.
Each test owns its connection and restores the properties it changes, so tests
can run individually without depending on earlier tests. No test resets the
instrument to obtain its initial state.

For unit tests, `driver` is disconnected and `mock_instrument` is attached to the
fake serial `resource`; `gpib_resource` covers GPIB-specific framing paths. The
`query_replies` fixture maps exact query strings to steady replies, so tests do
not depend on incidental query order. Unexpected queries fail immediately. Use
ordered `side_effect` replies only when testing a changing response or the query
order itself. Keep command and expected-value cases explicit in each test.

Waiting tests use `ManualClock` from `support.py` for monotonic time and sleep.
Advancing that clock verifies timeout boundaries without real delays. Simulation
tests share the connected `simulation` fixture and `simulation_clock`, which
patches internal monotonic/sleep sources without changing the public driver API. Each simulated connection is closed after its test.

## Choosing tests

Keep cases that catch distinct mistakes: wrong command routing, invalid inputs
reaching I/O, protocol framing, cleanup, acquisition, and signal/state behavior.
`cases.py` supplies one representative setting command per property, with literal
wire codes from chapter 5 of the SR830 manual. Expected commands must not be
computed from the enum values being checked.

Test shared type validation thoroughly through a representative public setting;
check other entry points with representative invalid inputs. The simulator
inherits this validation, so do not repeat the same cases against both classes.
Use simulator tests for measurement/state behavior and integration tests for
public round trips on either backend. Use `uv run --locked ty check` for annotation checking,
`uv run --locked ruff check .` for linting, and
`uv run --locked ruff format --check .` to verify formatting.

Coverage helps locate omissions; it is not a target to preserve by adding tests
of Python's enum machinery or unreachable private-helper combinations.

## Real hardware

Provide a VISA resource to run integration tests on an SR830. For native serial
access through the Python backend, select the serial extra:

```sh
uv sync --locked --extra serial
```

```sh
# Serial settings must match the front panel. The SR830 always requires 8 data bits.
uv run --locked --extra serial pytest tests/integration --resource-name "ASRL2::INSTR" \
    --visa-backend=@py --baud-rate 9600 --data-bits 8 --parity none --stop-bits 1

# Native GPIB response routing is inferred.
uv run --locked pytest tests/integration --resource-name "GPIB0::8::INSTR"

# Ambiguous Ethernet-to-GPIB adapter: explicitly choose the downstream interface.
uv run --locked pytest tests/integration \
    --resource-name "TCPIP0::192.0.2.10::1234::SOCKET" --output-interface 1
```

Keep `--extra serial` on `uv run` commands that need the serial extra; uv
synchronizes the selected extras for each run.

Use `--visa-backend=@py`, including the equals sign: pytest interprets a separate
`@py` argument as an argument-file reference. An explicit resource is never
silently replaced with a virtual instrument if connection or initialization fails.
The fixture checks the model identification before yielding the instrument to a
test, closes the resource on exit, and closes the resource manager it creates.
Unit tests keep using fake VISA resources even during a hardware run.

| Option | Meaning | Default |
| --- | --- | --- |
| `--resource-name` | VISA resource or alias | VirtualSR830 |
| `--visa-backend` | PyVISA backend or library path | PyVISA default |
| `--output-interface` | Instrument-side RS232 (0) or GPIB (1) | Hardware: infer for native ASRL/GPIB; virtual: GPIB |
| `--visa-timeout` | VISA I/O timeout in milliseconds | 5000 |
| `--baud-rate` | Serial baud rate | VISA default |
| `--data-bits` | Serial data bits: 8 | Driver 8 |
| `--parity` | none, odd, even, mark, or space | VISA default |
| `--stop-bits` | 1, 1.5, or 2 | VISA default |
| `--write-termination` | LF, CR, or CRLF | Driver LF |
| `--allow-reset` | Run the `*RST` test on hardware | Off (virtual always runs it) |
| `--acquisition-timeout` | Maximum buffer-acquisition wait in seconds | 10 |

Serial options configure native VISA serial resources; configure the serial side
of an Ethernet adapter using the adapter's own interface. Tests do not set an
instrument's GPIB address or serial baud rate remotely.

Hardware tests exercise real I/O and temporarily change input configuration,
sensitivity, filters, reference and auxiliary outputs, displays, and local mode.
Fixtures attempt to restore changed properties even after failed assertions;
cleanup failures are reported. Connection initialization enables status registers,
normal I/O checks and clears command/device event registers, measurements check
overload/unlock latches, and disconnect returns the front panel to
local mode. Buffer tests stop acquisition and erase the existing trace buffers;
previous buffer contents and scan activity cannot be restored. Setup tests
overwrite setting buffer 9. Auto-function tests run auto gain, reserve, phase,
and offset against the applied signal, then restore the affected settings.
With `--allow-reset`, the reset test saves the current setup to buffer 9, sends
`*RST`, and recalls it, then writes the recorded settings back through the
public setters in case the recall misses any; factory defaults, including the
1 Vrms sine output, apply until the recall. The `*PSC` round trip is an expected
failure on serial hardware: firmware 1.07 over RS232 rejects `*PSC 0`/`*PSC 1`
as illegal commands and `*PSC?` always reads 65. FAST streaming tests run only when the instrument responds over
GPIB; over RS232, a test checks that FAST is rejected instead. `serial_poll` is
skipped on resources without native status polling.

Each test opens a fresh connection. Hardware connections wait at least 0.2 s
after the previous one closed, because some Ethernet-serial adapters reset a
session opened immediately after the last one closed.

The virtual driver models demodulated signals, settling, acquisition, registers,
and saved setups. Unit simulation tests patch internal time sources to avoid wall-clock delays; integration fixtures acquire actual simulated buffer points.
Instrument faults raise `InstrumentError`; input validation still raises
`ValueError`, and unconfirmed transport failures preserve VISA exceptions.
Hardware measurements require an input/reference configuration without overload
or unlock faults. `unit/test_errors.py` covers fault decoding and timeout recovery
with fake resources.
See the [simulation guide](../README.md#simulation) for controls and physical scope.
Physical signal accuracy and transport compatibility require a hardware run.

## Selection and coverage

```sh
uv run --locked pytest -m unit
uv run --locked pytest -m integration
uv run --locked pytest -m hardware --resource-name "GPIB0::8::INSTR"
uv run --locked pytest --cov --cov-report=term-missing
```

Without a resource, `hardware` selects no tests. With a resource, all integration
tests are marked `hardware`. Collection and `--help`
never connect an instrument. Avoid parallel execution against a single physical
instrument; changing its settings from multiple tests concurrently is unsupported.
