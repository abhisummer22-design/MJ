"""Confirmation binding validation and authorization token verification."""

from datetime import UTC, datetime

from mj.confirmation.models import ConfirmationItem
from mj.domain.enums import ConfirmationStatus
from mj.security.models import PermissionEvaluationInput

# The arguments that say what these tools will do. An approval covers exactly those, as the user saw them.
_BOUND_ARGUMENTS: dict[str, tuple[str, ...]] = {
    "system.power_control": ("action",),
    "system.radio_control": ("radio", "action"),
}


def _plain(value: object) -> str:
    return str(getattr(value, "value", value) or "").strip().lower()


def validate_confirmation_binding(
    confirmation: ConfirmationItem,
    input_data: PermissionEvaluationInput,
) -> tuple[bool, str]:
    """Validate that the provided confirmation record strictly matches the exact action request."""
    # 1. State check: Must be explicitly APPROVED
    if confirmation.status != ConfirmationStatus.APPROVED:
        return (
            False,
            f"Confirmation '{confirmation.confirmation_id}' is not in APPROVED state (current: {confirmation.status.value}).",
        )

    # 2. Expiration check
    now = datetime.now(UTC)
    if confirmation.expires_at:
        exp_tz = (
            confirmation.expires_at if confirmation.expires_at.tzinfo else confirmation.expires_at.replace(tzinfo=UTC)
        )
        if exp_tz <= now:
            return False, f"Confirmation '{confirmation.confirmation_id}' has expired."

    # 3. Tool Binding check
    if input_data.tool_name and confirmation.tool_name != input_data.tool_name:
        return False, (
            f"Confirmation tool mismatch: approved for '{confirmation.tool_name}', "
            f"attempting to execute '{input_data.tool_name}'."
        )

    # 4. Task ID Binding check
    if confirmation.task_id and input_data.task_id and confirmation.task_id != input_data.task_id:
        return False, (
            f"Confirmation task mismatch: approved for task '{confirmation.task_id}', "
            f"attempting execution under task '{input_data.task_id}'."
        )

    # 5. Target / Recipient Binding check (Prevents modified target attacks)
    if confirmation.target and input_data.target:
        conf_target = confirmation.target.lower().strip()
        req_target = input_data.target.lower().strip()
        if conf_target != req_target and conf_target not in req_target and req_target not in conf_target:
            return False, (
                f"Confirmation target mismatch: approved for '{confirmation.target}', "
                f"attempting execution against modified target '{input_data.target}'."
            )

    # 6. Detailed Argument Binding check for File Operations (Source & Destination Integrity)
    if (
        input_data.tool_name
        in (
            "system.file_operations",
            "system.rename_file",
            "system.copy_file",
            "system.move_file",
            "system.delete_file",
        )
        and confirmation.arguments_summary
        and input_data.action_arguments
    ):
        conf_args = confirmation.arguments_summary
        req_args = input_data.action_arguments

        # Operation check
        conf_op = str(conf_args.get("operation") or "").lower().strip()
        req_op = str(req_args.get("operation") or "").lower().strip()
        if conf_op and req_op and conf_op != req_op:
            return False, (
                f"Confirmation operation mismatch: approved for operation '{conf_op}', "
                f"attempting execution with operation '{req_op}'."
            )

        # Source check
        conf_src = str(conf_args.get("source") or conf_args.get("src") or "").lower().strip().replace("\\", "/")
        req_src = str(req_args.get("source") or req_args.get("src") or "").lower().strip().replace("\\", "/")
        if conf_src and req_src and conf_src != req_src:
            return False, (
                f"Confirmation source mismatch: approved for source '{conf_src}', "
                f"attempting execution with modified source '{req_src}'."
            )

        # Destination check
        conf_dst = str(conf_args.get("destination") or conf_args.get("dst") or "").lower().strip().replace("\\", "/")
        req_dst = str(req_args.get("destination") or req_args.get("dst") or "").lower().strip().replace("\\", "/")
        if conf_dst and req_dst and conf_dst != req_dst:
            return False, (
                f"Confirmation destination mismatch: approved for destination '{conf_dst}', "
                f"attempting execution with modified destination '{req_dst}'."
            )

    # 7. Power and radio actions: an approval for "restart" cannot be replayed as "shutdown", nor one for
    #    turning Bluetooth off as turning Wi-Fi off. A missing value counts as different from a given one.
    for name in _BOUND_ARGUMENTS.get(input_data.tool_name or "", ()):
        approved = _plain((confirmation.arguments_summary or {}).get(name))
        requested = _plain((input_data.action_arguments or {}).get(name))
        if approved != requested:
            return False, (
                f"Confirmation {name} mismatch: approved for '{approved or 'nothing'}', "
                f"attempting execution with '{requested or 'nothing'}'."
            )

    return True, "Confirmation binding verified."

