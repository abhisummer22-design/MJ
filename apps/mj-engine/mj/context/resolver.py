"""Reference detection and contextual resolution module."""

import re

from mj.context.models import (
    ContextReference,
    ConversationContext,
    ReferenceType,
    ResolutionStatus,
)
from mj.context.policy import (
    CONTAINER_REFERENCES,
    OBJECT_REFERENCES,
    ORDINAL_REFERENCES,
)


class ReferenceResolver:
    """Detects and resolves anaphoric, demonstrative, and ordinal references against context."""

    def detect_references(self, text: str, turn_number: int) -> list[ContextReference]:
        """Scan input text for reference markers and return candidate ContextReference objects."""
        lower_text = text.lower()
        references: list[ContextReference] = []

        # 1. Match multi-word or single-word ordinal references
        for pattern in sorted(ORDINAL_REFERENCES, key=len, reverse=True):
            if re.search(r"\b" + re.escape(pattern) + r"\b", lower_text):
                references.append(
                    ContextReference(
                        raw_reference=pattern,
                        ref_type=ReferenceType.RESULT,
                        source_turn=turn_number,
                    )
                )
                break  # Match primary ordinal

        # 2. Match container references ("usme", "isme", "in it")
        for pattern in sorted(CONTAINER_REFERENCES, key=len, reverse=True):
            if re.search(r"\b" + re.escape(pattern) + r"\b", lower_text):
                references.append(
                    ContextReference(
                        raw_reference=pattern,
                        ref_type=ReferenceType.APPLICATION,
                        source_turn=turn_number,
                    )
                )
                break

        # 3. Match object references ("usko", "isko", "it", "this")
        for pattern in sorted(OBJECT_REFERENCES, key=len, reverse=True):
            if re.search(r"\b" + re.escape(pattern) + r"\b", lower_text):
                # Avoid duplicating if already matched in container
                if not any(r.raw_reference == pattern for r in references):
                    references.append(
                        ContextReference(
                            raw_reference=pattern,
                            ref_type=ReferenceType.OBJECT,
                            source_turn=turn_number,
                        )
                    )
                break

        return references

    def resolve_reference(
        self,
        reference: ContextReference,
        context: ConversationContext,
    ) -> ContextReference:
        """Resolve a detected reference using current conversation context state."""
        ref_text = reference.raw_reference.lower()

        # Case 1: Ordinal Reference ("pehla wala", "first one", etc.)
        if ref_text in ORDINAL_REFERENCES:
            reference.ref_type = ReferenceType.RESULT
            if context.active_object:
                reference.resolved_target = context.active_object
                reference.status = ResolutionStatus.RESOLVED
                reference.confidence = 0.95
            elif context.active_candidates:
                reference.resolved_target = context.active_candidates[0]
                reference.status = ResolutionStatus.RESOLVED
                reference.confidence = 0.90
            else:
                reference.status = ResolutionStatus.NOT_FOUND
                reference.confidence = 0.0
            return reference

        # Case 2: Container Reference ("usme", "isme", "inside")
        if ref_text in CONTAINER_REFERENCES:
            reference.ref_type = ReferenceType.APPLICATION
            if context.active_website:
                reference.resolved_target = context.active_website
                reference.status = ResolutionStatus.RESOLVED
                reference.confidence = 0.95
            elif context.active_application:
                reference.resolved_target = context.active_application
                reference.status = ResolutionStatus.RESOLVED
                reference.confidence = 0.95
            elif context.active_subject:
                reference.resolved_target = context.active_subject
                reference.status = ResolutionStatus.RESOLVED
                reference.confidence = 0.90
            else:
                reference.status = ResolutionStatus.NOT_FOUND
                reference.confidence = 0.0
            return reference

        # Case 3: Object Reference ("usko", "isko", "it", "yeh")
        if ref_text in OBJECT_REFERENCES:
            reference.ref_type = ReferenceType.OBJECT
            # Check for ambiguity if multiple distinct active candidates exist
            if len(context.active_candidates) > 1:
                reference.status = ResolutionStatus.AMBIGUOUS
                reference.candidate_targets = list(context.active_candidates)
                reference.resolved_target = None
                reference.confidence = 0.50
                return reference

            if context.active_application:
                reference.resolved_target = context.active_application
                reference.status = ResolutionStatus.RESOLVED
                reference.confidence = 0.90
            elif context.active_subject:
                reference.resolved_target = context.active_subject
                reference.status = ResolutionStatus.RESOLVED
                reference.confidence = 0.85
            else:
                reference.status = ResolutionStatus.NOT_FOUND
                reference.confidence = 0.0
            return reference

        reference.status = ResolutionStatus.NOT_FOUND
        return reference
