"""House copy taken from human-edited NL112–NL116, separate from story evidence."""

WELCOME = "Welcome to the SOMA MATER weekly newsletter."
DESCRIPTION = (
    "At SOMA MATER, we deliver comprehensive research and advisory services focused on "
    "Food & Water Security and Net Zero Transition in the MENA Region. To help our clients "
    "navigate these topics and understand the regional narrative, we accelerate problem-solving "
    "and unlock new opportunities through Strategic Advisory and/or Projects."
)
EDITION = (
    "This weekly newsletter highlights selected stories in Food & Water Security and "
    "Net Zero Transition, along with SOMA MATER's analysis and perspective."
)
SIGNOFF = "Sustainably yours,\nThe SOMA team"


def house_copy(contact_url: str = "") -> dict[str, str]:
    # Historical PDFs contain a contact link, but it is not assumed to be a current
    # configuration. Only an explicitly configured URL can appear in new drafts.
    closing = "Thank you for reading the SOMA MATER weekly newsletter."
    if contact_url:
        closing = (
            "For more about SOMA MATER's research and advisory services in Food & Water "
            "Security and Net Zero Transition, contact us:\n" + contact_url
        )
    return {
        "welcome": WELCOME,
        "description": DESCRIPTION,
        "edition": EDITION,
        "signoff": SIGNOFF,
        "closing": closing,
    }
