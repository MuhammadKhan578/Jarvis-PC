"""Modular robotics layer with a safe simulator and honest hardware boundary.

No physical robot is controlled by this module.  It provides:

* a small adapter interface (``RobotAdapter``) that a real driver can implement;
* a deterministic in-memory simulator used by tests and demos;
* a motion guard with workspace/speed/step limits;
* a two-turn move confirmation that a model or remote caller cannot mint;
* an immediate emergency stop and a permission level.

A real adapter must be added explicitly and must re-check its own hardware
limits.  Nothing here pretends that a simulator moved a physical robot.
"""
from __future__ import annotations

import math
import re
import secrets
import time
from dataclasses import dataclass, field

from . import core

MOVE_TTL = 30.0
DEFAULT_MAX_SPEED = 0.25      # metres / second
DEFAULT_MAX_STEP = 0.50       # metres per single confirmed move
DEFAULT_WORKSPACE = (-1.0, 1.0, -1.0, 1.0, 0.0, 1.0)  # xmin xmax ymin ymax zmin zmax

ALLOWED_LEVELS = ("guest", "user", "admin")


@dataclass
class MotionLimits:
    x_min: float = DEFAULT_WORKSPACE[0]
    x_max: float = DEFAULT_WORKSPACE[1]
    y_min: float = DEFAULT_WORKSPACE[2]
    y_max: float = DEFAULT_WORKSPACE[3]
    z_min: float = DEFAULT_WORKSPACE[4]
    z_max: float = DEFAULT_WORKSPACE[5]
    max_speed: float = DEFAULT_MAX_SPEED
    max_step: float = DEFAULT_MAX_STEP

    def as_dict(self) -> dict:
        return {
            "x": [self.x_min, self.x_max],
            "y": [self.y_min, self.y_max],
            "z": [self.z_min, self.z_max],
            "max_speed_mps": self.max_speed,
            "max_step_m": self.max_step,
        }


@dataclass
class RobotState:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    battery: float = 100.0
    estop: bool = False
    moving: bool = False
    connected: bool = False

    def as_dict(self) -> dict:
        return {
            "position": {"x": round(self.x, 3), "y": round(self.y, 3),
                         "z": round(self.z, 3)},
            "battery": round(self.battery, 1),
            "estop": self.estop,
            "moving": self.moving,
            "connected": self.connected,
        }


class RobotUnavailable(RuntimeError):
    """Raised when no real adapter is connected.  Never faked as success."""


class RobotAdapter:
    """Interface a real robot driver must implement."""

    name = "adapter"
    is_simulated = False

    def connect(self) -> str:
        raise RobotUnavailable("No robot adapter is configured.")

    def disconnect(self) -> str:
        return "Disconnected."

    def state(self) -> RobotState:
        raise RobotUnavailable("No robot adapter is configured.")

    def move_to(self, x: float, y: float, z: float, speed: float) -> RobotState:
        raise RobotUnavailable("No robot adapter is configured.")

    def stop(self) -> str:
        return "Stop requested."

    def emergency_stop(self) -> str:
        return "Emergency stop requested."

    def reset_estop(self) -> str:
        raise RobotUnavailable("This adapter does not support resetting its emergency stop.")


@dataclass
class SimulatedRobot(RobotAdapter):
    """Deterministic simulator.  It never talks to hardware."""

    name: str = "simulated-arm"
    is_simulated: bool = True
    state_obj: RobotState = field(default_factory=RobotState)
    history: list[dict] = field(default_factory=list)

    def connect(self) -> str:
        self.state_obj.connected = True
        return "Simulated robot connected. No physical hardware is attached."

    def disconnect(self) -> str:
        self.state_obj.connected = False
        self.state_obj.moving = False
        return "Simulated robot disconnected."

    def state(self) -> RobotState:
        return self.state_obj

    def move_to(self, x: float, y: float, z: float, speed: float) -> RobotState:
        if not self.state_obj.connected:
            raise RobotUnavailable("The simulated robot is not connected.")
        if self.state_obj.estop:
            raise RobotUnavailable("Emergency stop is active; movement is refused.")
        self.state_obj.moving = True
        # Simulation: the point is validated by the guard, so jump to it and
        # draw the battery down a little.  No real motion is claimed.
        self.state_obj.x, self.state_obj.y, self.state_obj.z = x, y, z
        self.state_obj.moving = False
        self.state_obj.battery = max(0.0, self.state_obj.battery - 0.05)
        self.history.append({"t": time.time(), "x": x, "y": y, "z": z,
                             "speed": speed, "simulated": True})
        return self.state_obj

    def stop(self) -> str:
        self.state_obj.moving = False
        return "Simulated robot stopped."

    def emergency_stop(self) -> str:
        self.state_obj.estop = True
        self.state_obj.moving = False
        return "Simulated robot emergency stop active."

    def reset_estop(self) -> str:
        self.state_obj.estop = False
        self.state_obj.moving = False
        return "Simulated emergency stop reset."


@dataclass
class PendingMove:
    x: float
    y: float
    z: float
    speed: float
    expires: float


@dataclass
class MotionGuard:
    limits: MotionLimits = field(default_factory=MotionLimits)

    def check(self, x: float, y: float, z: float, speed: float) -> str:
        for value in (x, y, z, speed):
            if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                return "Move values must be finite numbers."
        if speed <= 0:
            return "Speed must be greater than zero."
        if speed > self.limits.max_speed:
            return f"Speed {speed:.2f} m/s exceeds the limit {self.limits.max_speed:.2f} m/s."
        if not (self.limits.x_min <= x <= self.limits.x_max):
            return f"X {x:.2f} is outside the safe workspace."
        if not (self.limits.y_min <= y <= self.limits.y_max):
            return f"Y {y:.2f} is outside the safe workspace."
        if not (self.limits.z_min <= z <= self.limits.z_max):
            return f"Z {z:.2f} is outside the safe workspace."
        return ""

    def check_step(self, start: RobotState, x: float, y: float, z: float) -> str:
        distance = math.dist((start.x, start.y, start.z), (x, y, z))
        if distance > self.limits.max_step:
            return (f"Move distance {distance:.2f} m exceeds the per-move limit "
                    f"{self.limits.max_step:.2f} m.")
        return ""


class RoboticsController:
    """Owns one adapter, the permission level and pending move approvals."""

    def __init__(self, adapter: RobotAdapter | None = None,
                 guard: MotionGuard | None = None,
                 permission: str = "user") -> None:
        self.adapter = adapter or SimulatedRobot()
        self.guard = guard or MotionGuard()
        self.permission = permission if permission in ALLOWED_LEVELS else "user"
        self._pending: dict[str, PendingMove] = {}

    # -- state -------------------------------------------------------------
    def is_simulated(self) -> bool:
        return bool(getattr(self.adapter, "is_simulated", False))

    def status(self) -> dict:
        try:
            state = self.adapter.state().as_dict()
        except Exception as exc:
            state = {"error": str(exc)}
        return {
            "adapter": getattr(self.adapter, "name", "unknown"),
            "simulated": self.is_simulated(),
            "permission": self.permission,
            "connected": state.get("connected", False),
            "state": state,
            "limits": self.guard.limits.as_dict(),
            "pending_move": bool(self._pending),
        }

    def status_text(self) -> str:
        info = self.status()
        state = info["state"]
        if "position" in state:
            pos = state["position"]
            where = f"x={pos['x']} y={pos['y']} z={pos['z']}"
        else:
            where = state.get("error", "unavailable")
        kind = "SIMULATED (no hardware)" if info["simulated"] else "real adapter"
        return (f"Robot: {info['adapter']} ({kind}), permission {info['permission']}, "
                f"{where}, battery {state.get('battery', '?')}%, "
                f"estop {'ACTIVE' if state.get('estop') else 'clear'}")

    # -- permissions -------------------------------------------------------
    def set_permission(self, level: str, approved: bool = False) -> str:
        level = (level or "").strip().lower()
        if level not in ALLOWED_LEVELS:
            return f"Unknown permission '{level}'."
        if level == "admin" and self.permission != "admin" and not approved:
            core.audit("robot_permission", level, "blocked: local approval required",
                       risk="high")
            return ("Admin robot permission requires local approval. "
                    "Nothing has been changed.")
        self.permission = level
        core.audit("robot_permission", level, "changed", risk="high")
        return f"Robot permission set to {level}."

    # -- movement ----------------------------------------------------------
    def request_move(self, x: float, y: float, z: float,
                     speed: float = DEFAULT_MAX_SPEED * 0.5) -> dict:
        if core.command_source() != "local":
            core.audit("robot_move", f"{x},{y},{z}", "blocked: remote source",
                       risk="high")
            return {"ok": False, "error": "Remote robot movement is blocked."}
        if self.permission == "guest":
            core.audit("robot_move", f"{x},{y},{z}", "blocked: guest permission",
                       risk="high")
            return {"ok": False, "error": "Guest permission cannot move the robot."}
        try:
            x, y, z, speed = float(x), float(y), float(z), float(speed)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Move values must be numbers."}
        problem = self.guard.check(x, y, z, speed)
        if problem:
            core.audit("robot_move", f"{x},{y},{z}", "blocked: " + problem,
                       risk="high")
            return {"ok": False, "error": problem}
        try:
            state = self.adapter.state()
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        if state.estop:
            core.audit("robot_move", f"{x},{y},{z}", "blocked: emergency stop",
                       risk="high")
            return {"ok": False, "error": "Emergency stop is active. Reset it locally first."}
        problem = self.guard.check_step(state, x, y, z)
        if problem:
            core.audit("robot_move", f"{x},{y},{z}", "blocked: " + problem,
                       risk="high")
            return {"ok": False, "error": problem}
        token = secrets.token_urlsafe(6)
        self._pending[token] = PendingMove(x, y, z, speed,
                                           time.time() + MOVE_TTL)
        core.audit("robot_move", f"{x},{y},{z}",
                   "confirmation requested", risk="high")
        return {
            "ok": True,
            "needs_confirmation": True,
            "token": token,
            "message": (f"Move to x={x:.2f} y={y:.2f} z={z:.2f} at "
                        f"{speed:.2f} m/s needs confirmation. Say "
                        "'confirm robot move' within 30 seconds. Nothing moved yet."),
        }

    def pending_token(self) -> str:
        now = time.time()
        for token, req in list(self._pending.items()):
            if now > req.expires:
                self._pending.pop(token, None)
        return next(iter(self._pending), "")

    def clear_pending(self) -> int:
        count = len(self._pending)
        self._pending.clear()
        return count

    def confirm_move(self) -> str:
        """Execute the pending move.  Only the local confirmation hook calls this."""
        if core.command_source() != "local":
            core.audit("robot_confirm", "", "blocked: remote source", risk="high")
            return "Remote robot movement is blocked. Nothing moved."
        token = self.pending_token()
        if not token:
            core.audit("robot_confirm", "", "blocked: no pending move", risk="high")
            return "No pending robot move. Ask for a move first. Nothing moved."
        req = self._pending.pop(token)
        if time.time() > req.expires:
            core.audit("robot_confirm", token, "blocked: expired", risk="high")
            return "The robot move confirmation expired. Nothing moved."
        if self.permission == "guest":
            core.audit("robot_confirm", token, "blocked: guest permission", risk="high")
            return "Guest permission cannot move the robot. Nothing moved."
        try:
            state = self.adapter.move_to(req.x, req.y, req.z, req.speed)
        except Exception as exc:
            core.audit("robot_confirm", token, f"failed: {exc}", risk="high")
            return f"Robot move failed: {exc}"
        core.audit("robot_confirm", token, "executed", risk="high")
        if self.is_simulated():
            return ("SIMULATION ONLY: simulated robot moved to "
                    f"x={state.x:.2f} y={state.y:.2f} z={state.z:.2f}. "
                    "No physical robot was moved.")
        return (f"Robot moved to x={state.x:.2f} y={state.y:.2f} "
                f"z={state.z:.2f}.")

    def stop(self) -> str:
        self.clear_pending()
        try:
            result = self.adapter.stop()
        except Exception as exc:
            return f"Stop failed: {exc}"
        core.audit("robot_stop", "", result, risk="high")
        return result if not self.is_simulated() else result + " (simulation)"

    def emergency_stop(self) -> str:
        self.clear_pending()
        try:
            result = self.adapter.emergency_stop()
        except Exception as exc:
            return f"Emergency stop failed: {exc}"
        core.audit("robot_estop", "", result, risk="high")
        return result if not self.is_simulated() else result + " (simulation)"

    def reset_estop(self, approved: bool = False) -> str:
        if core.command_source() != "local":
            return "Remote emergency-stop reset is blocked."
        if self.permission != "admin" and not approved:
            core.audit("robot_reset_estop", "", "blocked: admin approval required",
                       risk="high")
            return "Resetting the robot emergency stop requires admin approval."
        try:
            result = self.adapter.reset_estop()
        except Exception as exc:
            core.audit("robot_reset_estop", "", f"failed: {exc}", risk="high")
            return f"Emergency-stop reset failed: {exc}"
        core.audit("robot_reset_estop", "", "reset", risk="high")
        return result + " Confirm the workspace is clear before moving."

    def disconnect(self) -> str:
        self.clear_pending()
        return self.adapter.disconnect()


_CONTROLLER: RoboticsController | None = None


def controller() -> RoboticsController:
    global _CONTROLLER
    if _CONTROLLER is None:
        _CONTROLLER = RoboticsController()
    return _CONTROLLER


def reset_controller(adapter: RobotAdapter | None = None,
                     permission: str = "user") -> RoboticsController:
    """Test/demo helper: replace the singleton with a fresh controller."""
    global _CONTROLLER
    _CONTROLLER = RoboticsController(adapter=adapter, permission=permission)
    return _CONTROLLER


def robot_operation(action: str = "status", x: float = 0.0, y: float = 0.0,
                    z: float = 0.0, speed: float = DEFAULT_MAX_SPEED * 0.5) -> str:
    """Inspect or request safe robot actions.

    This tool can report status, request a confirmed move, and stop the robot.
    It cannot confirm a move or change permissions: those require the local
    user's spoken/typed confirmation, so a language model cannot move hardware
    on its own.  The default adapter is a simulator, and its replies always say
    "simulation"; a real adapter must be installed explicitly.

    action:
      status       - position, battery, emergency stop and limits
      move         - request a move to x/y/z (needs a local confirmation)
      stop         - stop motion and clear any pending move
      emergency_stop - immediate software stop
    x, y, z        - target position in metres
    speed          - metres per second, limited by the motion guard
    """
    act = (action or "status").strip().lower().replace("-", "_")
    ctl = controller()
    if act in ("status", "state", "info"):
        return ctl.status_text()
    if act in ("move", "goto", "go"):
        result = ctl.request_move(x, y, z, speed)
        return result.get("message") or result.get("error") or "Move request failed."
    if act in ("stop", "halt"):
        return ctl.stop()
    if act in ("estop", "emergency_stop", "emergency"):
        return ctl.emergency_stop()
    if act in ("confirm", "permission", "reset_estop", "reset"):
        return ("This action needs the local user's confirmation and is not "
                "available through the model. Nothing has been changed.")
    return "Unknown robot action. Use status, move, stop or emergency_stop."


def command_hook(text: str) -> bool:
    """Local natural-language robot commands.  True means handled."""
    low = re.sub(r"\s+", " ", re.sub(r"[^\w\s.]", " ", (text or "").lower())).strip()
    if not low:
        return False
    if re.fullmatch(r"(?:robot|robo)\s+(?:status|state|halat|report)", low):
        _say(controller().status_text())
        return True
    if re.fullmatch(r"(?:robot|robo)\s+(?:emergency\s+stop|estop)", low) or \
            re.fullmatch(r"(?:robot|robo)\s+(?:ko\s+)?(?:roko|stop|ruko)", low) or \
            re.fullmatch(r"stop\s+(?:the\s+)?(?:robot|robo)", low):
        _say(controller().emergency_stop())
        return True
    if re.fullmatch(r"confirm\s+(?:the\s+)?(?:robot|robo)\s+move", low) or \
            re.fullmatch(r"(?:robot|robo)\s+move\s+confirm", low):
        _say(controller().confirm_move())
        return True
    if re.fullmatch(r"cancel\s+(?:the\s+)?(?:robot|robo)\s+move", low):
        controller().clear_pending()
        _say("Pending robot move cancelled. Nothing moved.")
        return True
    match = re.fullmatch(
        r"(?:robot|robo)\s+move(?:\s+to)?\s+([-+]?\d*\.?\d+)\s+"
        r"([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)(?:\s+at\s+([-+]?\d*\.?\d+))?", low)
    if match:
        x, y, z = (float(match.group(i)) for i in (1, 2, 3))
        speed = float(match.group(4)) if match.group(4) else DEFAULT_MAX_SPEED * 0.5
        result = controller().request_move(x, y, z, speed)
        _say(result.get("message") or result.get("error") or "Move request failed.")
        return True
    return False


def _say(en: str, roman: str = "", urdu: str = "") -> None:
    try:
        core.say_lang(en, roman or en, urdu or en)
    except Exception:
        try:
            core.say(en)
        except Exception:
            pass
