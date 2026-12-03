"""Business logic only: spot warning signs of a job scam in an advert's text.

These rules WARN; they never prove a job is a scam, and no warning never means safe.
"""

import re

_RULES = (
    ("Safety: mentions a fee or purchase. Do not pay to get a job",
     r"\b(?:registration|application|processing|activation|verification|training|placement|"
     r"challenge|evaluation)\s+fees?\b|\b(?:buy|purchase|pay for)\b[^.!?]{0,40}\b(?:starter kit|training materials)\b"),
    ("Safety: mentions a deposit or sending money or crypto",
     r"\b(?:refundable|security|initial)\s+deposit\b|"
     r"\b(?:send|deposit|transfer)\b[^.!?,;]{0,30}\b(?:usdt|usdc|crypto|bitcoin|btc|money|funds)\b"
     r"[^.!?,;]{0,40}\b(?:to (?:start|unlock|activate|begin|verify)|first|upfront)\b"),
    ("Safety: mentions sending a cheque",
     r"\b(?:send|mail|issue)\s+you\s+a\s+che(?:ck|que)\b"),
    ("Safety: asks for ID or bank details in the advert",
     r"\b(?:send|share|provide|submit|attach|include)\b[^.!?;]{0,60}"
     r"\b(?:bank (?:account )?(?:details|information|number)|bvn|nin|credit card|"
     r"passport (?:number|copy|scan|photo)|national id|id card|social security number)\b"),
    ("Safety: mentions a wallet secret. Never share a seed phrase or private key",
     r"\b(?:send|share|provide|submit|enter|import)\b[^.!?;]{0,40}"
     r"\b(?:seed phrase|recovery phrase|private key)\b"),
    ("Safety: hiring seems to happen on Telegram or WhatsApp. Verify the company",
     r"\b(?:interview(?:ed|s)?|apply|contact (?:us|me|our hr|the hr|the hiring manager)|"
     r"message (?:us|me|our hr|the hiring manager))\b[^.!?;]{0,40}"
     r"\b(?:on|via|through)\s+(?:telegram|whatsapp)\b"),
    ("Safety: asks you to install software for an interview or call. "
     "Fake meeting apps are used to steal crypto wallets",
     r"\b(?:download|install)\b[^.!?;]{0,60}\b(?:(?:meeting|interview|video|conferencing|calling)"
     r"\s+(?:app|software|tool|client)|(?:for|to join|to attend)\s+(?:the|your|our)\s+"
     r"(?:interview|meeting|call))\b"),
    ("Safety: asks you to connect a wallet to apply. Do not connect one",
     r"\bconnect\s+your\s+(?:(?:crypto|web3)\s+)?wallet\s+(?:in order\s+)?"
     r"(?:to\s+(?:apply|continue|verify|register|start|proceed|begin)|"
     r"for\s+(?:the|your)\s+(?:application|interview|assessment))\b"),
    ("Safety: asks you to run their code. Never run unknown code on a device with a wallet",
     r"\b(?:clone|download)\b[^.!?;]{0,60}\b(?:repo|repository|project|code)\b"
     r"[^.!?;]{0,60}\b(?:run|execute|npm install)\b"),
    ("Safety: asks you to trade with your own money. Check this carefully",
     r"\btrad(?:e|ing)\s+(?:with\s+)?your\s+own\s+(?:funds|money|capital)\b"),
    ("Pay: may be paid only in tokens, not cash. Ask before you start",
     r"\b(?:paid|payment|pay|compensat(?:ed|ion)|rewards?)\b[^.!?;]{0,30}\b(?:in|with|via)\s+"
     r"(?:(?:project|native|our)\s+)*tokens?\b|\btoken[- ]only\b|\bin exchange for\s+tokens?\b"),
    ("Safety: promises guaranteed earnings",
     r"\bguaranteed\s+(?:(?:daily|weekly|monthly)\s+)?(?:income|earnings|profits?|returns?)\b"),
)
RULES = tuple((message, re.compile(pattern, re.IGNORECASE)) for message, pattern in _RULES)

FREE_EMAIL = re.compile(
    r"\b[\w.+-]+@(?:gmail|yahoo|hotmail|outlook|aol|proton|protonmail)\.[a-z.]{2,}", re.IGNORECASE)
FREE_EMAIL_WARNING = "Safety: uses a free personal email address. Verify the company"

# "We will never ask you to pay a registration fee" is reassurance, not a red flag.
NEGATION = re.compile(r"\b(?:never|no|not|don['’]t|won['’]t|without|beware|avoid)\b",
                      re.IGNORECASE)


def _is_denied(text: str, start: int, end: int) -> bool:
    """Is there a 'never/no/not' in the same clause, before or inside the match?"""
    clause_start = max(text.rfind(mark, 0, start) for mark in ".!?;,") + 1
    # A list such as "never ask for bank details, ID or fees" stays one thought.
    sentence_start = max(text.rfind(mark, 0, start) for mark in ".!?;") + 1
    sentence = text[sentence_start:start]
    if re.search(r"\b(?:never|will not|do not|don['’]t|won['’]t)\s+(?:\w+\s+){0,2}"
                 r"(?:ask|request|require|charge)", sentence, re.IGNORECASE):
        return True
    return NEGATION.search(text[clause_start:end]) is not None


def safety_warnings(description: str) -> tuple[str, ...]:
    found = []
    for message, pattern in RULES:
        if any(not _is_denied(description, m.start(), m.end())
               for m in pattern.finditer(description)):
            found.append(message)
    if FREE_EMAIL.search(description):
        found.append(FREE_EMAIL_WARNING)
    return tuple(found)
