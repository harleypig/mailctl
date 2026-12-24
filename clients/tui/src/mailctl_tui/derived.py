"""The value mailctl gives for a message's header under a comparison, and
what is said where it cannot be read. The filter form (#689) and Find
(#639) both ask for it: which part of a header a comparison tests is
mailctl's to say, never this client's.
"""

from collections.abc import Iterable

from . import retry
from .client import ApiError, ApiGone
from .render import error_code
from .text import one_line

__all__ = [
    "CANT_SHOW",
    "COMPARISON_FAILED",
    "NO_PASSWORD",
    "NO_PASSWORD_COMPARISON",
    "READ_FAILED",
    "declined",
    "like_params",
    "shows",
    "value_params",
    "values_in",
]

# What a value from the message that no field can show leaves.
CANT_SHOW = "A value can't be shown here; type one yourself."

# What is said once the user has declined to give the password, of a header
# just chosen and of a comparison just changed.
NO_PASSWORD = "No password given; type the value yourself."
NO_PASSWORD_COMPARISON = "No password given; the comparison is back as it was."

# The error popup's heading and how to go on, of the same two.
READ_FAILED = (
    "Read the header's value",
    "The header is chosen, and its value is empty. Type the value yourself.",
)
COMPARISON_FAILED = (
    "Change the comparison",
    "The comparison is back as it was. To change it anyway, type the values "
    "yourself, then choose it again.",
)


# ----------------------------------------------------------------------------
def like_params(message: dict) -> dict:
    """What asks mailctl for the filter for mail like ``message``."""
    params: dict = {
        "folder": message.get("folder"),
        "like": {"uid": message.get("uid")},
        "build_filter": True,
    }

    if message.get("uidvalidity") is not None:
        params["like"]["uidvalidity"] = message["uidvalidity"]

    return params


# ----------------------------------------------------------------------------
def value_params(
    like: dict, version: int, compare: str, headers: Iterable[str]
) -> dict:
    """What asks mailctl for the value of each of ``headers`` under
    ``compare``, from the message ``like`` (:func:`like_params`) names."""
    return {
        **like,
        "like": {**like["like"], "derive": ",".join(dict.fromkeys(headers))},
        "filter": {
            "version": version,
            # mailctl refuses criteria that test nothing, so a comparison
            # cannot go alone. Nothing is listed, and only the headers'
            # values are read from the answer.
            "criteria": {"compare": compare, "unread": True},
        },
    }


# ----------------------------------------------------------------------------
def values_in(document: object) -> dict[str, str]:
    """The answer's values, by header in lower case."""
    criteria = document.get("criteria") if isinstance(document, dict) else None

    return {
        str(term.get("header")).lower(): str(term.get("value"))
        for term in (criteria or {}).get("terms", [])
    }


# ----------------------------------------------------------------------------
def shows(value: str) -> bool:
    """Whether a field can show ``value``: only a character none can makes
    the two differ."""
    return one_line(value) == " ".join(value.split())


# ----------------------------------------------------------------------------
def declined(exc: ApiError | ApiGone) -> bool:
    """Whether the user has declined to give the password."""
    return isinstance(exc, ApiError) and (
        exc.halted == retry.DECLINED or error_code(exc) == "password_declined"
    )
