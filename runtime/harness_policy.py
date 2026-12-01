"""Task-independent control policies sharing the harness's original budgets."""
from .common import Fault

POLICIES = ("baseline", "plan-execute", "verify-final")

PLAN_REQUEST = (
    "Before executing this request, provide a brief practical plan using the user's "
    "requirements and available conversation only. Do not call tools in this planning "
    "turn or claim to have inspected files. Execution will follow in the next turn."
)
EXECUTE_REQUEST = (
    "Now execute the user's request using tools. Inspect the actual workspace, make "
    "the required changes and check the results. The plan is provisional: adapt it "
    "to observations. Finish with a concise account of the completed work."
)
VERIFY_REQUEST = (
    "Your proposed final answer is provisional. Before finalizing, use tools to "
    "check the actual output files or run relevant tests against the user's "
    "requirements. At least one successful tool result is required in this "
    "verification phase. If you find a problem, correct it and check again. "
    "Then provide the final answer. No external checker or hidden answers are available."
)


def validate_policy(policy):
    if policy not in POLICIES:
        raise ValueError("HARNESS_POLICY must be baseline, plan-execute or verify-final")
    return policy


class RunPolicy:
    """One state machine per user run; never persist its control turns as user text."""
    def __init__(self, name):
        self.name = validate_policy(name)
        self.phase = "plan" if name == "plan-execute" else "execute"
        self.verified = False

    def start(self, messages):
        if self.phase == "plan":
            messages.append({"role": "user", "content": PLAN_REQUEST})

    def accept_response(self, message, messages):
        """Return True only when this response may become the final result."""
        calls = message.get("tool_calls", [])
        if self.phase == "plan":
            if calls:
                raise Fault("validation", "Tools are forbidden during the planning phase")
            if not isinstance(message.get("content"), str) or not message["content"].strip():
                raise Fault("validation", "Planning phase requires a nonempty text plan")
            self.phase = "execute"
            messages.append({"role": "user", "content": EXECUTE_REQUEST})
            return False
        if calls:
            return False
        if self.name == "verify-final":
            if self.phase != "verify":
                self.phase = "verify"
                messages.append({"role": "user", "content": VERIFY_REQUEST})
                return False
            if not self.verified:
                raise Fault("validation", "Final answer requires a successful verification tool result")
        return True

    def observe_tool(self, result):
        if self.phase == "verify" and not result.get("error"):
            self.verified = True
