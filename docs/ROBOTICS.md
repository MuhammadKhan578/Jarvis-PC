# Robotics: modular adapter, simulator and motion safety

This is a Level 4 foundation, not a claim that a physical robot is connected.
No hardware driver ships in this release.

## What is real

- `jarvis_core/robotics.py` defines a `RobotAdapter` interface for a real
  driver: `connect`, `disconnect`, `state`, `move_to`, `stop`,
  `emergency_stop`, `reset_estop`.
- `SimulatedRobot` is a deterministic in-memory simulator. Every successful
  move reply says **SIMULATION ONLY** and that no physical robot moved.
- `MotionGuard` checks finite numbers, workspace bounds, a speed limit and a
  per-move distance limit before anything is requested.
- Movement is a two-turn local action:
  1. the tool or a voice phrase (`robot move to 0.2 0.1 0.3`) creates a
     pending request that expires after 30 seconds;
  2. only the local phrase `confirm robot move` executes it.
  The model cannot confirm via the tool: `robot_operation("confirm")` is
  refused, and a remote source is blocked.
- `robot stop` / `robot ko roko` and `robot emergency stop` clear pending
  movement and set the software emergency stop immediately.
- Permission levels are `guest`, `user` and `admin`. Guests cannot move.
  Escalation to `admin` and resetting an emergency stop require local
  approval; the model-facing tool cannot do either.

## Spoken / typed forms

| Phrase | Result |
|---|---|
| `robot status`, `robot halat` | Adapter, simulated/real label, position, battery, estop, limits |
| `robot move to 0.2 0.1 0.3`, `robot move to 0.2 0.1 0.3 at 0.1` | Creates a 30-second pending move; nothing moves yet |
| `confirm robot move`, `robot move confirm` | Executes the pending move locally |
| `cancel robot move` | Drops the pending move |
| `robot stop`, `robot ko roko`, `stop the robot` | Immediate software stop |
| `robot emergency stop` | Immediate software emergency stop |

## Tool surface

`robot_operation(action, x, y, z, speed)` supports:

- `status`
- `move` (request only)
- `stop`
- `emergency_stop`

It deliberately does **not** support `confirm`, `permission` or `reset_estop`.
A language model can ask for a move, but it cannot approve its own request.

## Honest limits

- The default adapter is a simulator. Diagnostics says
  `SIMULATED (no hardware)`.
- A real adapter must enforce its own hardware limits, watchdogs, current
  limits and physical emergency stop. This module cannot prove those exist.
- The software emergency stop is not a certified safety function. It does not
  replace a physical E-stop circuit.
- There is no sensor fusion, SLAM, path planning or collision avoidance yet.
  The guard is a bounds/step check, not a safety certification.
- The simulator jumps directly to a validated point; it is not a physics
  engine and does not test real dynamics.
- Permission levels are application-level. They are not an OS sandbox.

## Tests

`tests/test_robotics.py` covers the simulator label, two-turn confirmation,
guest denial, workspace/speed/step limits, non-finite input, emergency stop,
expiry, admin approval, remote blocking, the tool boundary, and the local
voice phrases. No hardware is touched.
