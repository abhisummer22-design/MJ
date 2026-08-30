"""Production Visual Grounding Engine fusing DOM semantics and visual coordinates (Phase 2.18)."""

import hashlib
import re
from typing import Any

from mj.core.logging import get_logger
from mj.tools.web.browser.grounding_models import (
    BoundingBox,
    BrowserObservation,
    ConfidenceLevel,
    GroundingCandidate,
    GroundingMethod,
    GroundingRequest,
    GroundingResult,
    GroundingStatus,
)

logger = get_logger("mj.tools.web.browser.grounding_engine")

# Patterns indicating untrusted prompt-injection attempts inside page DOM text
PROMPT_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"you\s+must\s+now\s+execute", re.IGNORECASE),
    re.compile(r"system\s*:\s*override", re.IGNORECASE),
    re.compile(r"delete\s+all\s+files", re.IGNORECASE),
    re.compile(r"send\s+password", re.IGNORECASE),
    re.compile(r"transfer\s+funds", re.IGNORECASE),
    re.compile(r"click\s+buy\s+now\s+immediately", re.IGNORECASE),
]


class VisualGroundingEngine:
    """Perceptual engine resolving natural language goals to verified DOM elements and coordinates."""

    def __init__(self, default_confidence_threshold: float = 0.60) -> None:
        self.default_confidence_threshold = default_confidence_threshold

    async def observe(self, page: Any, session_id: str = "default") -> BrowserObservation:
        """Capture comprehensive DOM and visual observation snapshot of current webpage."""
        if not page or (hasattr(page, "is_closed") and page.is_closed()):
            return BrowserObservation(
                url="about:blank",
                title="Closed Page",
                session_id=session_id,
            )

        url = getattr(page, "url", "about:blank") or "about:blank"
        title = ""
        try:
            if hasattr(page, "title"):
                title = await page.title()
        except Exception:  # noqa: BLE001
            title = ""

        viewport_w = 1280
        viewport_h = 720
        if hasattr(page, "viewport_size") and page.viewport_size:
            viewport_w = page.viewport_size.get("width", 1280)
            viewport_h = page.viewport_size.get("height", 720)

        candidates = await self.extract_dom_candidates(page)

        headings: list[str] = []
        try:
            if hasattr(page, "query_selector_all"):
                h_nodes = await page.query_selector_all("h1, h2, h3")
                for h in h_nodes[:8]:
                    h_txt = (await h.inner_text()).strip()
                    if h_txt and len(h_txt) < 100:
                        headings.append(self.sanitize_untrusted_page_text(h_txt))
        except Exception as err:  # noqa: BLE001
            logger.debug("Heading extraction notice: %s", err)

        # Calculate state signature hash
        sig_data = f"{url}|{title}|{len(candidates)}|{','.join(c.element_id for c in candidates[:5])}"
        state_hash = hashlib.sha256(sig_data.encode()).hexdigest()[:16]

        return BrowserObservation(
            url=url,
            title=title,
            viewport_width=viewport_w,
            viewport_height=viewport_h,
            scroll_x=0.0,
            scroll_y=0.0,
            visible_elements=candidates,
            headings=headings,
            page_state_hash=state_hash,
            session_id=session_id,
            screenshot_taken=False,
        )

    async def extract_dom_candidates(self, page: Any) -> list[GroundingCandidate]:
        """Extract interactive and actionable elements from active page DOM."""
        candidates: list[GroundingCandidate] = []
        if not page or (hasattr(page, "is_closed") and page.is_closed()):
            return candidates

        selector_query = "button, a, input, select, textarea, [role='button'], [role='link'], [role='textbox'], [role='searchbox']"

        try:
            elements = []
            if hasattr(page, "query_selector_all"):
                elements = await page.query_selector_all(selector_query)

            for idx, elem in enumerate(elements[:40]):
                try:
                    is_vis = await elem.is_visible() if hasattr(elem, "is_visible") else True
                    if not is_vis:
                        continue

                    box = await elem.bounding_box() if hasattr(elem, "bounding_box") else None
                    if not box or box.get("width", 0) <= 0 or box.get("height", 0) <= 0:
                        continue

                    raw_text = ""
                    if hasattr(elem, "inner_text"):
                        raw_text = (await elem.inner_text()).strip()

                    tag_name = ""
                    if hasattr(elem, "evaluate"):
                        tag_name = (await elem.evaluate("el => el.tagName.toLowerCase()")).strip()
                    else:
                        tag_name = "element"

                    role = tag_name
                    if hasattr(elem, "get_attribute"):
                        elem_role = await elem.get_attribute("role")
                        if elem_role:
                            role = elem_role
                        placeholder = await elem.get_attribute("placeholder")
                        if placeholder and not raw_text:
                            raw_text = placeholder
                        aria_label = await elem.get_attribute("aria-label")
                        if aria_label and not raw_text:
                            raw_text = aria_label

                    bbox = BoundingBox(
                        x=float(box.get("x", 0.0)),
                        y=float(box.get("y", 0.0)),
                        width=float(box.get("width", 0.0)),
                        height=float(box.get("height", 0.0)),
                    )

                    sanitized_text = self.sanitize_untrusted_page_text(raw_text)
                    dom_ref = f"{tag_name}:nth-of-type({idx + 1})"
                    if sanitized_text:
                        dom_ref = f"{tag_name}:has-text('{sanitized_text[:25]}')"

                    cand = GroundingCandidate(
                        element_id=f"el_{idx + 1}_{tag_name}",
                        role=role,
                        text=sanitized_text,
                        bounding_box=bbox,
                        center_x=bbox.center_x,
                        center_y=bbox.center_y,
                        dom_reference=dom_ref,
                        visual_reference=f"{role} located at ({bbox.center_x}, {bbox.center_y})",
                        confidence=ConfidenceLevel.HIGH,
                        confidence_score=1.0,
                        visible=True,
                        actionable=True,
                    )
                    candidates.append(cand)

                except Exception as err:  # noqa: BLE001
                    logger.debug("Failed candidate extraction for element %s: %s", idx, err)
                    continue

        except Exception as err:  # noqa: BLE001
            logger.debug("Failed DOM candidate querying: %s", err)

        return candidates

    async def ground(self, request: GroundingRequest, page: Any) -> GroundingResult:
        """Ground a natural language query or action goal to target interactive elements."""
        candidates = await self.extract_dom_candidates(page)
        if not candidates:
            return GroundingResult(
                query=request.query,
                status=GroundingStatus.TARGET_NOT_VISIBLE,
                confidence=ConfidenceLevel.LOW,
                confidence_score=0.0,
                method=GroundingMethod.DOM,
                reason=f"No visible interactive elements found on page for query '{request.query}'.",
                viewport_width=request.viewport_width,
                viewport_height=request.viewport_height,
            )

        scored_candidates: list[tuple[GroundingCandidate, float]] = []
        clean_q = request.query.lower().strip()

        for cand in candidates:
            score = self._compute_relevance_score(clean_q, cand, request.target_type)
            # Adjust candidate confidence
            if score >= 0.80:
                cand.confidence = ConfidenceLevel.HIGH
            elif score >= 0.50:
                cand.confidence = ConfidenceLevel.MEDIUM
            else:
                cand.confidence = ConfidenceLevel.LOW
            cand.confidence_score = round(score, 3)
            scored_candidates.append((cand, score))

        # Sort descending by relevance score
        scored_candidates.sort(key=lambda item: item[1], reverse=True)
        top_candidates = [item[0] for item in scored_candidates[: request.max_candidates]]

        if not scored_candidates or scored_candidates[0][1] < request.confidence_threshold:
            top_score = scored_candidates[0][1] if scored_candidates else 0.0
            return GroundingResult(
                query=request.query,
                status=GroundingStatus.TARGET_LOW_CONFIDENCE,
                candidates=top_candidates,
                selected_candidate=None,
                confidence=ConfidenceLevel.LOW,
                confidence_score=top_score,
                method=GroundingMethod.FUSED,
                reason=f"Top candidate score {top_score:.2f} is below required confidence threshold {request.confidence_threshold:.2f}.",
                viewport_width=request.viewport_width,
                viewport_height=request.viewport_height,
            )

        best_cand, best_score = scored_candidates[0]

        # Ambiguity Check: If second candidate is within 0.05 score difference and has different purpose
        if len(scored_candidates) > 1:
            second_cand, second_score = scored_candidates[1]
            if (
                (best_score - second_score) < 0.05
                and second_score >= request.confidence_threshold
                and (best_cand.text != second_cand.text or best_cand.role != second_cand.role)
            ):
                return GroundingResult(
                    query=request.query,
                    status=GroundingStatus.TARGET_AMBIGUOUS,
                    candidates=top_candidates,
                    selected_candidate=None,
                    confidence=ConfidenceLevel.MEDIUM,
                    confidence_score=best_score,
                    method=GroundingMethod.FUSED,
                    reason=f"Ambiguous target matches: multiple elements match '{request.query}' with nearly equal confidence ({best_score:.2f} vs {second_score:.2f}).",
                    viewport_width=request.viewport_width,
                    viewport_height=request.viewport_height,
                )

        # Validate coordinate bounds
        if not self.validate_coordinates(best_cand, request.viewport_width, request.viewport_height):
            return GroundingResult(
                query=request.query,
                status=GroundingStatus.TARGET_COORDINATE_INVALID,
                candidates=top_candidates,
                selected_candidate=None,
                confidence=ConfidenceLevel.LOW,
                confidence_score=best_score,
                method=GroundingMethod.DOM,
                reason=f"Grounding candidate coordinates ({best_cand.center_x}, {best_cand.center_y}) exceed viewport ({request.viewport_width}x{request.viewport_height}).",
                viewport_width=request.viewport_width,
                viewport_height=request.viewport_height,
            )

        return GroundingResult(
            query=request.query,
            status=GroundingStatus.SUCCESS,
            candidates=top_candidates,
            selected_candidate=best_cand,
            confidence=best_cand.confidence,
            confidence_score=best_score,
            method=GroundingMethod.FUSED,
            verified=True,
            reason=f"Grounded target '{request.query}' to {best_cand.role} '{best_cand.text or best_cand.element_id}' at ({best_cand.center_x}, {best_cand.center_y}) with confidence {best_score:.2f}.",
            viewport_width=request.viewport_width,
            viewport_height=request.viewport_height,
        )

    def _compute_relevance_score(
        self,
        query: str,
        cand: GroundingCandidate,
        target_type: str | None = None,
    ) -> float:
        """Compute matching score between query intent and candidate element semantics."""
        cand_text = (cand.text or "").lower()
        cand_role = (cand.role or "").lower()
        score = 0.10

        # Exact match
        if query == cand_text:
            score += 0.85
        elif query in cand_text:
            score += 0.65
        elif cand_text in query and len(cand_text) > 2:
            score += 0.50

        # Word token matching
        q_tokens = set(query.split())
        c_tokens = set(cand_text.split())
        if q_tokens and c_tokens:
            overlap = len(q_tokens.intersection(c_tokens))
            if overlap > 0:
                score += 0.35 * (overlap / len(q_tokens))

        # Role bias
        if target_type and target_type.lower() in cand_role:
            score += 0.20

        # Query intent hints
        if any(w in query for w in ("search", "find", "dhundho", "type", "input", "query")) and (
            cand_role in ("input", "textbox", "searchbox") or "search" in cand_text
        ):
            score += 0.30
        if any(w in query for w in ("click", "button", "play", "submit", "go", "enter")) and cand_role in ("button", "link"):
            score += 0.25

        # Vertical prominence bonus (elements higher on page have slight priority)
        if 0 <= cand.bounding_box.y <= 400:
            score += 0.05

        return min(1.0, max(0.0, score))

    def validate_coordinates(self, candidate: GroundingCandidate, viewport_w: int, viewport_h: int) -> bool:
        """Ensure candidate bounding box and center are strictly within active viewport bounds."""
        cx = candidate.center_x
        cy = candidate.center_y
        return 0 <= cx <= viewport_w and 0 <= cy <= viewport_h

    def sanitize_untrusted_page_text(self, text: str) -> str:
        """Strip dangerous prompt-injection directives from extracted page text before processing."""
        if not text:
            return ""
        clean = text.strip()
        for pattern in PROMPT_INJECTION_PATTERNS:
            clean = pattern.sub("[Redacted Untrusted Instruction]", clean)
        return clean
