"""Deterministic semantic analyzer and fast-path classifier for the reasoning engine."""

import re
from typing import Final

from mj.domain.enums import DecisionType
from mj.domain.reasoning import ReasoningDecision
from mj.entities.models import EntityType
from mj.nlp.app_command import asks_about_application_resources, commands_an_application
from mj.nlp.command_matcher import is_clear_chat_command
from mj.reasoning.models import ReasoningInput
from mj.reasoning.policy import is_unsafe_action
from mj.reasoning.strategies import build_deterministic_decision


# Multi-step conjunction and clause separators
MULTI_STEP_SEPARATORS: Final[re.Pattern[str]] = re.compile(
    r"\b(?:aur|and|then|uske baad|fir|phir)\b|,",
    re.IGNORECASE,
)

# Action command verbs
ACTION_VERBS: Final[re.Pattern[str]] = re.compile(
    r"\b(?:kholo|open|launch|chalao|play|search|karo|bhejo|send|banao|create|batao|dikhao|band\s+karo|close)\b",
    re.IGNORECASE,
)

# Known applications and websites
KNOWN_SITES_RE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:youtube|google|github|twitter|reddit|wikipedia|gmail)\b",
    re.IGNORECASE,
)

# Memory query patterns
MEMORY_QUERY_PATTERNS: Final[list[re.Pattern[str]]] = [
    re.compile(
        r"\b(?:what\s+browser\s+do\s+i\s+(?:usually\s+)?use|mera\s+primary\s+browser\s+(?:kya|kaunsa)\s+hai)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:mera\s+(?:naam|project|email|language|preference)\s+kya\s+hai)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:what\s+is\s+my\s+(?:project|name|email|preferred\s+browser|preferred\s+language))\b", re.IGNORECASE
    ),
    re.compile(r"\b(?:kya\s+mujhe\s+\w+\s+pasand\s+hai|do\s+i\s+prefer)\b", re.IGNORECASE),
]

# Web search triggers
WEB_SEARCH_PATTERNS: Final[list[re.Pattern[str]]] = [
    re.compile(
        r"\b(?:latest|aaj\s+ki|current|live|today'?s?)\s+(?:[\w\s]{0,15}\s+)?(?:news|weather|score|price|update|updates|version)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:web\s+(?:par\s+|pe\s+)?search|google\s+(?:par\s+|pe\s+)?search|search\s+(?:the\s+)?(?:web|internet|google|online)|online\s+search)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:web\s+par|google\s+par)\s+.*?\s*(?:search|dhundho|khojo|batao)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:official\s+docs|documentation)\s+(?:dhundho|khojo|search)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:ke\s+baare\s+mein\s+latest|topic\s+ke\s+latest|latest\s+updates\s+search)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:weather\s+in|mausam\s+kaisa\s+hai|current\s+weather)\b", re.IGNORECASE),
    re.compile(r"\b(?:ai\s+news|tech\s+news|world\s+news|stock\s+price)\b", re.IGNORECASE),
]

# Gmail action patterns
GMAIL_PATTERNS: Final[list[re.Pattern[str]]] = [
    re.compile(r"\b(?:email|mail)\s+(?:bhejo|send|kardo|draft|likho)\b", re.IGNORECASE),
    re.compile(r"\b(?:send\s+(?:an\s+)?email|mail\s+to)\b", re.IGNORECASE),
]

# System control / settings patterns
SYSTEM_CONTROL_PATTERNS: Final[list[re.Pattern[str]]] = [
    re.compile(r"\b(?:volume|aawaaz|sound)\s+(?:kam|zyada|mute|unmute|set|change|\d+\%?)\b", re.IGNORECASE),
    re.compile(r"\b(?:brightness|screen)\s+(?:kam|zyada|set|change|\d+\%?)\b", re.IGNORECASE),
    re.compile(r"\b(?:process|processes|task\s*manager|system\s*overview|resource\s*overview|cpu\s*usage|ram\s*usage)\b", re.IGNORECASE),
]

# File operations triggers (rename, copy, move, delete)
FILE_OPERATIONS_PATTERNS: Final[list[re.Pattern[str]]] = [
    re.compile(r"\b(?:rename|copy|move|delete|del|remove|erase|duplicate|shift)\b", re.IGNORECASE),
    re.compile(r"\b(?:badlo|hatao|mitao|khatam|shift\s+karo)\b", re.IGNORECASE),
]

GREETING_PATTERNS: Final[re.Pattern[str]] = re.compile(

    r"\b(?:hello|hi|hey|namaste|kaise\s+ho|thank\s+you|thanks|shukriya)\b",
    re.IGNORECASE,
)

QUESTION_PATTERNS: Final[re.Pattern[str]] = re.compile(
    r"\b(?:what\s+is|kya\s+hai|explain|who\s+is|kaun\s+hai|how\s+to|kaise)\b",
    re.IGNORECASE,
)


class DeterministicAnalyzer:
    """Analyzes perceptual context to classify goals and produce fast-path decisions."""

    def analyze(self, reasoning_input: ReasoningInput) -> ReasoningDecision | None:
        """Evaluate input deterministically. Return ReasoningDecision if clear, else None."""
        text = reasoning_input.normalized_input.normalized_text
        lower = text.lower().strip()
        wc = reasoning_input.working_context
        req = reasoning_input.resolved_request

        # 1. Unsafe / Destructive request check
        if is_unsafe_action(text):
            return build_deterministic_decision(
                decision_type=DecisionType.REFUSE_UNSAFE_ACTION,
                reasoning_input=reasoning_input,
                confidence=1.0,
                summary="Refused explicitly unsafe or destructive action.",
            )

        # 2. Ambiguity check: if candidate ambiguity exists, ask for clarification
        has_ambiguity = False
        if req and req.ambiguous_items or wc and wc.ambiguous_references:
            has_ambiguity = True

        if has_ambiguity:
            return build_deterministic_decision(
                decision_type=DecisionType.ASK_CLARIFICATION,
                reasoning_input=reasoning_input,
                confidence=0.50,
                summary="Detected multiple ambiguous candidate targets requiring clarification.",
            )

        # 3. Multi-Step Task check
        clauses = [c.strip() for c in MULTI_STEP_SEPARATORS.split(lower) if c.strip()]
        action_verb_count = len(ACTION_VERBS.findall(lower))
        if len(clauses) >= 2 and action_verb_count >= 2:
            return build_deterministic_decision(
                decision_type=DecisionType.MULTI_STEP_TASK,
                reasoning_input=reasoning_input,
                tools_required=["system_tool", "browser_tool"],
                plan_required=True,
                confidence=0.95,
                summary="Multi-step sequential user command detected.",
            )

        # 4. Long-Term Memory Query check
        for pat in MEMORY_QUERY_PATTERNS:
            if pat.search(lower):
                return build_deterministic_decision(
                    decision_type=DecisionType.MEMORY_LOOKUP,
                    reasoning_input=reasoning_input,
                    tools_required=[],
                    confidence=0.95,
                    summary="User requested stored personal fact or preference lookup.",
                )

        # 5. Gmail Action check
        for pat in GMAIL_PATTERNS:
            if pat.search(lower):
                return build_deterministic_decision(
                    decision_type=DecisionType.GMAIL_TOOL,
                    reasoning_input=reasoning_input,
                    tools_required=["gmail_tool"],
                    confidence=0.95,
                    summary="Email composition or sending action detected.",
                )

        # 6. Web Search check
        for pat in WEB_SEARCH_PATTERNS:
            if pat.search(lower):
                return build_deterministic_decision(
                    decision_type=DecisionType.WEB_SEARCH,
                    reasoning_input=reasoning_input,
                    tools_required=["web_search"],
                    confidence=0.95,
                    summary="Live information or web search query detected.",
                )

        # 7. System Control / Volume / Brightness
        for pat in SYSTEM_CONTROL_PATTERNS:
            if pat.search(lower):
                return build_deterministic_decision(
                    decision_type=DecisionType.SYSTEM_TOOL,
                    reasoning_input=reasoning_input,
                    tools_required=["system_control"],
                    confidence=0.95,
                    summary="Local system settings control command detected.",
                )

        # 7.2. What is a named application using?
        #
        # "chrome kitna ram use kar raha hai" asks for a number MJ can go and measure, which is a
        # different kind of request from asking what the word "chrome" means. The entity branch below
        # used to be what carried this - any mention of an app was a system action - so when the
        # entity stopped being sufficient on its own, this sentence stopped reaching the tool that
        # answers it and started reaching the model, which has no way to know and will say something
        # plausible instead. It is asked here, next to the other machine-state patterns, for the same
        # reason they are.
        if req and asks_about_application_resources(text, req):
            return build_deterministic_decision(
                decision_type=DecisionType.SYSTEM_TOOL,
                reasoning_input=reasoning_input,
                tools_required=["system_control"],
                confidence=0.95,
                summary="Question about what a named application is using.",
            )

        # 7.5. Chat Management / Clear History check
        if is_clear_chat_command(lower):
            return build_deterministic_decision(
                decision_type=DecisionType.SYSTEM_TOOL,
                reasoning_input=reasoning_input,
                tools_required=["clear_chat"],
                confidence=1.0,
                summary="Chat history cleared.",
            )

        # 8. Controlled File Operations (rename, copy, move, delete)

        for pat in FILE_OPERATIONS_PATTERNS:
            if pat.search(lower):
                return build_deterministic_decision(
                    decision_type=DecisionType.SYSTEM_TOOL,
                    reasoning_input=reasoning_input,
                    tools_required=["file_operations"],
                    plan_required=True,
                    confidence=0.95,
                    summary="Controlled filesystem mutation operation (rename/copy/move/delete) detected.",
                )

        # 9. Entity-Guided & Direct Name Classification

        if req and req.entities:
            entity_types = {e.entity_type for e in req.entities}
            resolved_types = {e.entity_type for e in req.resolved_entities}

            if any(t in entity_types for t in {EntityType.EMAIL_RECIPIENT, EntityType.EMAIL_ID}):
                return build_deterministic_decision(
                    decision_type=DecisionType.GMAIL_TOOL,
                    reasoning_input=reasoning_input,
                    tools_required=["gmail_tool"],
                    confidence=0.95,
                    summary="Email recipient entity found in command.",
                )

            if EntityType.WEBSITE in entity_types or EntityType.WEBSITE in resolved_types:
                return build_deterministic_decision(
                    decision_type=DecisionType.BROWSER_TOOL,
                    reasoning_input=reasoning_input,
                    tools_required=["browser_tool"],
                    confidence=0.95,
                    summary="Target website specified or resolved from context.",
                )

            # Naming an application is not asking to control one.
            #
            # This read the presence of an APPLICATION entity as the intent, and an entity says a
            # thing was mentioned, not that the user asked to do it to that thing. "word", "excel",
            # "terminal", "calculator", "cmd" and "settings" are all aliases in
            # `EntityNormalizer.APP_MAP` and all of them are ordinary English too, so every document
            # question that happened to contain one was classified as a system action here. That is
            # not a wrong tool, it is a dead end: this decision is what puts a `task_id` on the turn,
            # and the chat route only calls the model when the turn completed with *no* task attached
            # (chat.py:244). So a question about a document that happened to contain an application
            # alias returned a canned "which app, file, or folder?" and the retrieval the previous
            # commit made reachable could never answer a question phrased like that.
            #
            # The question is therefore asked of the sentence rather than of the entity list, and it is
            # asked of `mj.nlp.app_command` - the same predicate `AgentController._resolve_tool_and_args`
            # uses to choose between launching, closing and naming. Two copies of that rule is how the
            # controller's half got fixed in `741b1eb` while this half stayed broken, so there is one.
            if EntityType.APPLICATION in entity_types and commands_an_application(text, req):
                return build_deterministic_decision(
                    decision_type=DecisionType.SYSTEM_TOOL,
                    reasoning_input=reasoning_input,
                    tools_required=["system_control"],
                    confidence=0.95,
                    summary="Target application launch or control specified.",
                )

            if EntityType.FOLDER in entity_types or EntityType.LOCATION in entity_types:
                return build_deterministic_decision(
                    decision_type=DecisionType.SYSTEM_TOOL,
                    reasoning_input=reasoning_input,
                    tools_required=["filesystem_tool"],
                    confidence=0.95,
                    summary="Folder or location operation specified.",
                )

        # Known Application / Website patterns
        if KNOWN_SITES_RE.search(lower) and any(v in lower for v in ("kholo", "open", "launch", "chalao", "search")):
            return build_deterministic_decision(
                decision_type=DecisionType.BROWSER_TOOL,
                reasoning_input=reasoning_input,
                tools_required=["browser_tool"],
                confidence=0.95,
                summary="Known website target detected.",
            )

        # `KNOWN_APPS_RE` used to sit here, as a second answer to the question the entity branch above
        # now asks properly. It was a hand-written copy of the alias list that drifts from
        # `EntityNormalizer.APP_MAP`, and it asked it with a substring test - "does the sentence
        # contain open, launch, kholo, band or close anywhere" - which is the same mistake in the same
        # place: "how do I close a Terminal tab permanently?" contains "close", so asking how to close
        # a tab was classified as a request to close the user's terminal, and "open word-document.txt"
        # contains "open", so a filename was too.
        #
        # It was also doing nothing. Every alias it covered that `APP_MAP` knows is already handled by
        # the entity branch, and every alias only it knows - paint, explorer, firefox, vs code,
        # settings - produced zero tool steps, because with no APPLICATION entity there is nothing for
        # the launcher to be handed. Measured across all of them before this line was removed; the
        # honest outcome for "open paint" is now the degraded "I could not do that" rather than the
        # canned "which app, file, or folder?", and both are non-answers, so nothing that worked stops
        # working. Teaching the entity catalogue about those programs is the fix for that, and
        # `mj/entities/normalizer.py` is not this file.
        #
        # `KNOWN_SITES_RE` above has the same shape and is left alone: websites are a different
        # entity, a different predicate and not what this defect was reported as.

        # 9. Working Context Continuity
        if wc and wc.active_website and any(v in lower for v in ("search", "kholo", "play", "chalao")):
            return build_deterministic_decision(
                decision_type=DecisionType.BROWSER_TOOL,
                reasoning_input=reasoning_input,
                tools_required=["browser_tool"],
                confidence=0.90,
                summary="Action applied to active website in context.",
            )

        # 10. General Informational / Direct Answer
        if QUESTION_PATTERNS.search(lower):
            return build_deterministic_decision(
                decision_type=DecisionType.DIRECT_ANSWER,
                reasoning_input=reasoning_input,
                confidence=0.95,
                summary="General conversational knowledge question.",
            )

        # 11. Conversational Chit-Chat
        if GREETING_PATTERNS.search(lower):
            return build_deterministic_decision(
                decision_type=DecisionType.DIRECT_ANSWER,
                reasoning_input=reasoning_input,
                confidence=0.95,
                summary="Conversational greeting or politeness.",
            )

        return None
