"""Application resolver matching queries against discovered application records."""

import re

from mj.tools.system.applications.discovery import ApplicationDiscoveryService
from mj.tools.system.applications.errors import ApplicationErrorCode
from mj.tools.system.applications.models import (
    ApplicationCandidate,
    ApplicationRecord,
    ResolutionResult,
)


class ApplicationResolver:
    """Matches user application queries or identifiers to concrete ApplicationRecords."""

    def __init__(self, discovery_service: ApplicationDiscoveryService | None = None) -> None:
        self.discovery_service = discovery_service or ApplicationDiscoveryService()

    def resolve(
        self,
        query: str | None = None,
        application_id: str | None = None,
    ) -> ResolutionResult:
        """Resolve a query or application_id to a single trusted ApplicationRecord."""
        # 1. Resolve by Explicit Application ID
        if application_id:
            record = self.discovery_service.get_by_id(application_id)
            if record:
                candidate = ApplicationCandidate(record=record, score=1.0, match_type="exact_id")
                return ResolutionResult(resolved=True, record=record, candidates=[candidate])
            return ResolutionResult(
                resolved=False,
                is_ambiguous=False,
                error_code=ApplicationErrorCode.APPLICATION_NOT_FOUND,
                message=f"Application ID '{application_id}' was not found in catalog.",
            )

        if not query or not query.strip():
            return ResolutionResult(
                resolved=False,
                is_ambiguous=False,
                error_code=ApplicationErrorCode.APPLICATION_TARGET_INVALID,
                message="No application query or ID was provided.",
            )

        clean_query = query.strip()
        forbidden_chars = {";", "&", "|", "`", "\n", "\r", "<", ">", "$"}
        if any(c in clean_query for c in forbidden_chars):
            return ResolutionResult(
                resolved=False,
                is_ambiguous=False,
                error_code=ApplicationErrorCode.APPLICATION_TARGET_INVALID,
                message="Application query contains forbidden command separator characters.",
            )
        catalog = self.discovery_service.discover_applications()
        candidates = self._score_candidates(clean_query, catalog)

        if not candidates:
            return ResolutionResult(
                resolved=False,
                is_ambiguous=False,
                error_code=ApplicationErrorCode.APPLICATION_NOT_FOUND,
                message=f"Application matching '{clean_query}' was not found.",
            )

        # Sort candidates descending by score
        candidates.sort(key=lambda c: c.score, reverse=True)
        top = candidates[0]

        # 2. Check for Ambiguity among top candidates
        if len(candidates) > 1:
            second = candidates[1]
            # If top two candidates have very close scores and different executables, flag ambiguity
            if (
                abs(top.score - second.score) < 0.05
                and top.record.executable_path.lower() != second.record.executable_path.lower()
                and top.score < 0.98
            ):
                ambig_names = [c.record.display_name for c in candidates[:3]]
                return ResolutionResult(
                    resolved=False,
                    is_ambiguous=True,
                    candidates=candidates,
                    error_code=ApplicationErrorCode.APPLICATION_AMBIGUOUS,
                    message=f"Application query '{clean_query}' is ambiguous between: {', '.join(ambig_names)}.",
                )

        if top.score >= 0.60:
            return ResolutionResult(
                resolved=True,
                record=top.record,
                candidates=candidates,
            )

        return ResolutionResult(
            resolved=False,
            is_ambiguous=False,
            candidates=candidates,
            error_code=ApplicationErrorCode.APPLICATION_NOT_FOUND,
            message=f"No confident match found for '{clean_query}' (top score: {top.score:.2f}).",
        )

    def _normalize(self, text: str) -> str:
        """Strip punctuation and whitespace for normalized fuzzy comparisons."""
        return re.sub(r"[^a-zA-Z0-9]", "", text).lower()

    def _score_candidates(self, query: str, catalog: list[ApplicationRecord]) -> list[ApplicationCandidate]:
        """Score all catalog entries against the given query string."""
        q_raw = query.lower()
        q_norm = self._normalize(query)
        candidates: list[ApplicationCandidate] = []

        for rec in catalog:
            name_raw = rec.display_name.lower()
            name_norm = self._normalize(rec.display_name)
            exe_raw = rec.executable_name.lower()
            exe_base = exe_raw.removesuffix(".exe")

            score = 0.0
            match_type = "none"

            # Check exact display name
            if q_raw == name_raw:
                score = 0.99
                match_type = "exact_name"
            # Check exact executable name or base
            elif q_raw == exe_raw or q_raw == exe_base:
                score = 0.98
                match_type = "exact_executable"
            # Check aliases
            elif any(q_raw == a.lower() for a in rec.aliases):
                score = 0.95
                match_type = "exact_alias"
            # Check normalized equality (e.g. 'vscode' vs 'vs code')
            elif q_norm == name_norm or q_norm == self._normalize(exe_base):
                score = 0.90
                match_type = "normalized"
            # Check alias normalized
            elif any(q_norm == self._normalize(a) for a in rec.aliases):
                score = 0.88
                match_type = "alias_normalized"
            # Check word boundary prefix or substring
            elif q_raw in name_raw or name_raw in q_raw:
                score = 0.75
                match_type = "substring_name"
            elif any(q_raw in a.lower() for a in rec.aliases):
                score = 0.70
                match_type = "substring_alias"

            if score > 0.0:
                candidates.append(ApplicationCandidate(record=rec, score=score, match_type=match_type))

        return candidates
