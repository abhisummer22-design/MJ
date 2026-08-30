"""WorkingContextBuilder for combining NLP, conversation context, and entities into bounded working context."""

import re

from mj.context.models import ConversationContext
from mj.domain.common import utc_now
from mj.entities.models import Entity, EntityType, ResolvedRequest
from mj.working_context.models import ContextSource, WorkingContext
from mj.working_context.policy import (
    CONTEXT_MAX_ACTIONS,
    CONTEXT_MAX_ENTITIES,
    CONTEXT_MAX_REFERENCES,
    CONTEXT_MAX_TURNS,
    CORRECTION_MARKERS,
    TOPIC_CONTINUATION_MARKERS,
    TOPIC_SHIFT_MARKERS,
)
from mj.working_context.ranking import rank_and_prune_entities


class WorkingContextBuilder:
    """Builder responsible for synthesizing raw conversational signals into coherent working context."""

    @staticmethod
    def _format_topic_casing(topic_str: str, original_text: str) -> str:
        """Format topic title while preserving full uppercase acronyms from original text."""
        orig_words = {w.lower(): w for w in re.findall(r"\b[A-Za-z0-9_]+\b", original_text)}
        words: list[str] = []
        for w in topic_str.split():
            orig = orig_words.get(w.lower())
            if orig and orig.isupper() and len(orig) > 1:
                words.append(orig)
            else:
                words.append(w.capitalize())
        return " ".join(words)

    @classmethod
    def extract_topic(cls, text: str, current_topic: str | None = None) -> str | None:
        """Deterministically extract topic or detect topic switching vs continuation."""
        clean = text.strip()
        lower = clean.lower()

        # 1. Topic Shift Markers ("waise weather batao", "by the way ...")
        for shift_marker in TOPIC_SHIFT_MARKERS:
            if re.search(r"\b" + re.escape(shift_marker) + r"\b", lower):
                # Remove shift marker and command noise
                after = re.split(re.escape(shift_marker), lower, flags=re.IGNORECASE)[-1]
                topic = re.sub(
                    r"\b(?:batao|karo|bataiye|dekhna hai|kholna hai|please)\b", "", after, flags=re.IGNORECASE
                )
                topic = re.sub(r"[^\w\s]", "", topic).strip()
                if topic:
                    return cls._format_topic_casing(topic, text)

        # 2. Pronouns / Anaphoric Continuation ("usme kya issues hain?", "uske bugs batao")
        is_continuation = any(re.search(r"\b" + re.escape(m) + r"\b", lower) for m in TOPIC_CONTINUATION_MARKERS)
        if is_continuation and current_topic:
            return current_topic

        # 3. Direct subject/query detection ("AIQA ka dashboard batao", "weather batao")
        topic_match = re.search(
            r"^([\w\s]+?)\s+(?:ka|ki|ke)\s+([\w\s]+?)(?:\s+(?:batao|dikhao|kholo|dekhna hai))?$", lower
        )
        if topic_match:
            sub = topic_match.group(1).strip()
            item = topic_match.group(2).strip()
            # Clean filler words
            sub = re.sub(r"\b(?:mujhe|waise|please)\b", "", sub, flags=re.IGNORECASE).strip()
            item = re.sub(r"\b(?:batao|dikhao|kholo|dekhna hai|kya hai)\b", "", item, flags=re.IGNORECASE).strip()
            if sub and item:
                return cls._format_topic_casing(f"{sub} {item}", text)

        # General single-subject phrase
        cleaned_general = re.sub(
            r"\b(?:mujhe|batao|dikhao|kholo|karo|kardo|search|open|please|ka|ki|ke|baat)\b",
            "",
            lower,
            flags=re.IGNORECASE,
        ).strip()
        cleaned_general = re.sub(r"[^\w\s]", "", cleaned_general).strip()
        if len(cleaned_general) >= 3 and not is_continuation:
            return cls._format_topic_casing(cleaned_general, text)

        return current_topic

    def build(
        self,
        session_id: str,
        resolved_request: ResolvedRequest,
        conversation_context: ConversationContext,
        existing_context: WorkingContext | None = None,
    ) -> WorkingContext:
        """Construct an updated WorkingContext instance combining all conversational layers."""
        text = resolved_request.normalized_input.normalized_text
        lower = text.lower().strip()
        is_correction = any(re.search(r"\b" + re.escape(marker) + r"\b", lower) for marker in CORRECTION_MARKERS)

        # 1. Instantiate or preserve baseline context
        ctx = existing_context or WorkingContext(
            session_id=session_id,
            conversation_id=conversation_context.conversation_id,
        )

        ctx.conversation_id = conversation_context.conversation_id or ctx.conversation_id
        ctx.current_turn = len(conversation_context.recent_turns)
        ctx.last_user_input = text
        ctx.last_resolved_request = resolved_request

        # 2. Topic Tracking
        ctx.current_topic = self.extract_topic(text, current_topic=ctx.current_topic)
        ctx.active_subject = conversation_context.active_subject or ctx.current_topic

        # 3. Extract Explicit Entities by Type
        direct_apps = [e for e in resolved_request.entities if e.entity_type == EntityType.APPLICATION]
        direct_sites = [e for e in resolved_request.entities if e.entity_type == EntityType.WEBSITE]
        direct_locations = [
            e for e in resolved_request.entities if e.entity_type in {EntityType.PATH, EntityType.LOCATION}
        ]
        direct_queries = [e for e in resolved_request.entities if e.entity_type == EntityType.SEARCH_QUERY]
        direct_objects = [e for e in resolved_request.entities if e.entity_type in {EntityType.FILE, EntityType.FOLDER}]

        # 4. Multi-Dimensional State Updates & Correction Handling
        # 4a. Application Dimension
        if direct_apps:
            latest_app = direct_apps[-1].normalized_value
            ctx.active_application = latest_app
            ctx.fact_sources["active_application"] = ContextSource.EXPLICIT_USER
        elif is_correction and not direct_apps:
            # Explicit correction marker without new app does not reset existing app unless contradicted
            pass

        # 4b. Website Dimension
        if direct_sites:
            latest_site = direct_sites[-1].normalized_value
            ctx.active_website = latest_site
            ctx.fact_sources["active_website"] = ContextSource.EXPLICIT_USER

        # 4c. Location Dimension
        if direct_locations:
            latest_loc = direct_locations[-1].normalized_value
            ctx.active_location = latest_loc
            ctx.fact_sources["active_location"] = ContextSource.EXPLICIT_USER

        # 4d. Search Query & Active Object Dimension
        if direct_queries:
            latest_query = direct_queries[-1].normalized_value
            ctx.active_search_query = latest_query
            ctx.active_object = latest_query
            ctx.fact_sources["active_search_query"] = ContextSource.EXPLICIT_USER
            ctx.fact_sources["active_object"] = ContextSource.EXPLICIT_USER
        elif direct_objects:
            latest_obj = direct_objects[-1].normalized_value
            ctx.active_object = latest_obj
            ctx.fact_sources["active_object"] = ContextSource.EXPLICIT_USER

        # 4e. Contextual Inferences from Reference Resolutions
        for resolved_ent in resolved_request.resolved_entities:
            if resolved_ent.entity_type == EntityType.APPLICATION and not direct_apps:
                ctx.active_application = resolved_ent.normalized_value
                ctx.fact_sources["active_application"] = ContextSource.INFERRED
            elif resolved_ent.entity_type == EntityType.WEBSITE and not direct_sites:
                ctx.active_website = resolved_ent.normalized_value
                ctx.fact_sources["active_website"] = ContextSource.INFERRED
            elif resolved_ent.entity_type in {EntityType.PATH, EntityType.LOCATION} and not direct_locations:
                ctx.active_location = resolved_ent.normalized_value
                ctx.fact_sources["active_location"] = ContextSource.INFERRED

        # 5. Entity Pooling, Ranking & Pruning
        all_entities: list[Entity] = []
        if ctx.recent_entities:
            all_entities.extend(ctx.recent_entities)
        all_entities.extend(resolved_request.entities)
        all_entities.extend(resolved_request.resolved_entities)

        active_vals = {
            v
            for v in [
                ctx.active_application,
                ctx.active_website,
                ctx.active_object,
                ctx.active_location,
                ctx.active_search_query,
            ]
            if v
        }

        ctx.current_entities = list(resolved_request.entities)
        ctx.recent_entities = rank_and_prune_entities(
            entities=all_entities,
            max_count=CONTEXT_MAX_ENTITIES,
            active_values=active_vals,
            current_topic=ctx.current_topic,
        )

        # 6. Reference History & Ambiguity Preservation
        if resolved_request.references:
            ctx.recent_references.extend(resolved_request.references)
            if len(ctx.recent_references) > CONTEXT_MAX_REFERENCES:
                ctx.recent_references = ctx.recent_references[-CONTEXT_MAX_REFERENCES:]

        ctx.unresolved_references = list(resolved_request.unresolved_items)
        ctx.ambiguous_references = [dict(item) for item in resolved_request.ambiguous_items]

        # 7. Action Hints & Turn Sync
        ctx.recent_actions = list(conversation_context.recent_actions[-CONTEXT_MAX_ACTIONS:])
        ctx.recent_turns = list(conversation_context.recent_turns[-CONTEXT_MAX_TURNS:])

        # 8. Confidence Assignment (Confidence != Permission)
        ctx.confidence = resolved_request.confidence
        if ctx.ambiguous_references:
            ctx.confidence = min(ctx.confidence, 0.50)
        elif ctx.unresolved_references:
            ctx.confidence = min(ctx.confidence, 0.70)

        ctx.updated_at = utc_now()
        return ctx
