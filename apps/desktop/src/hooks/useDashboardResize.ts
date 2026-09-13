import { useCallback, useEffect, useRef, useState } from "react";

export const CHAT_MIN_WIDTH = 320;
export const ORB_MIN_WIDTH = 350;
export const CHAT_MAX_RATIO = 0.60;
export const SIDEBAR_WIDTH = 300;
export const HANDLE_WIDTH = 6;
export const STORAGE_KEY = "mj:dashboard:chat-width";
export const DEFAULT_CHAT_WIDTH = 380;

export interface WidthLimits {
  min: number;
  max: number;
  availableWorkspace: number;
}

export function calculateWidthLimits(containerWidth: number): WidthLimits {
  const safeContainerWidth = containerWidth > 0 ? containerWidth : 1200;
  const isSidebarVisible = safeContainerWidth > 900;
  const effectiveSidebarWidth = isSidebarVisible ? SIDEBAR_WIDTH : 0;
  const availableWorkspace = Math.max(0, safeContainerWidth - effectiveSidebarWidth - HANDLE_WIDTH);

  const min = CHAT_MIN_WIDTH;
  const maxByRatio = availableWorkspace * CHAT_MAX_RATIO;
  const maxByOrb = availableWorkspace - ORB_MIN_WIDTH;
  const max = Math.max(min, Math.min(maxByRatio, maxByOrb));

  return { min, max, availableWorkspace };
}

export function useDashboardResize(containerRef: React.RefObject<HTMLDivElement | null>) {
  const [chatWidth, setChatWidth] = useState<number>(() => {
    try {
      if (typeof window !== "undefined" && window.localStorage) {
        const stored = localStorage.getItem(STORAGE_KEY);
        if (stored) {
          const val = parseFloat(stored);
          if (!isNaN(val) && val >= CHAT_MIN_WIDTH) {
            return val;
          }
        }
      }
    } catch {
      // LocalStorage might be inaccessible in some environments
    }
    return DEFAULT_CHAT_WIDTH;
  });

  const [isDragging, setIsDragging] = useState(false);
  const startXRef = useRef(0);
  const startWidthRef = useRef(chatWidth);
  const limitsRef = useRef<WidthLimits>({
    min: CHAT_MIN_WIDTH,
    max: 600,
    availableWorkspace: 1000,
  });

  const clampWidth = useCallback((width: number, containerWidth: number) => {
    const limits = calculateWidthLimits(containerWidth);
    limitsRef.current = limits;
    return Math.min(Math.max(width, limits.min), limits.max);
  }, []);

  const updateWidth = useCallback(
    (newWidth: number, containerWidth: number) => {
      const clamped = clampWidth(newWidth, containerWidth);
      setChatWidth(clamped);
      try {
        if (typeof window !== "undefined" && window.localStorage) {
          localStorage.setItem(STORAGE_KEY, String(Math.round(clamped)));
        }
      } catch {
        // Ignore storage write errors
      }
      return clamped;
    },
    [clampWidth],
  );

  // Monitor container size changes and clamp chatWidth dynamically
  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const onResize = () => {
      const rect = container.getBoundingClientRect();
      const limits = calculateWidthLimits(rect.width);
      limitsRef.current = limits;
      setChatWidth((current) => {
        return Math.min(Math.max(current, limits.min), limits.max);
      });
    };

    onResize();

    if (typeof ResizeObserver !== "undefined") {
      const observer = new ResizeObserver(onResize);
      observer.observe(container);
      return () => observer.disconnect();
    }
  }, [containerRef]);

  // Global pointer dragging
  useEffect(() => {
    if (!isDragging) return;

    const onPointerMove = (e: PointerEvent) => {
      const container = containerRef.current;
      if (!container) return;
      const rect = container.getBoundingClientRect();
      const deltaX = e.clientX - startXRef.current;
      // Handle is at the Chat <-> Orb boundary; 1:1 direct tracking
      const targetWidth = startWidthRef.current + deltaX;
      updateWidth(targetWidth, rect.width);
    };

    const onPointerUp = () => {
      setIsDragging(false);
    };

    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    window.addEventListener("pointercancel", onPointerUp);

    const prevUserSelect = document.body.style.userSelect;
    const prevCursor = document.body.style.cursor;
    document.body.style.userSelect = "none";
    document.body.style.cursor = "col-resize";

    return () => {
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
      window.removeEventListener("pointercancel", onPointerUp);
      document.body.style.userSelect = prevUserSelect;
      document.body.style.cursor = prevCursor;
    };
  }, [isDragging, containerRef, updateWidth]);

  const handlePointerDown = useCallback((e: React.PointerEvent) => {
    if (e.button !== 0) return; // Only primary mouse button
    e.preventDefault();
    e.stopPropagation();
    startXRef.current = e.clientX;
    startWidthRef.current = chatWidth;
    setIsDragging(true);
  }, [chatWidth]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      const container = containerRef.current;
      const containerWidth = container ? container.getBoundingClientRect().width : 1200;
      const step = e.shiftKey ? 48 : 16;

      if (e.key === "ArrowLeft") {
        e.preventDefault();
        updateWidth(chatWidth - step, containerWidth);
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        updateWidth(chatWidth + step, containerWidth);
      } else if (e.key === "Home") {
        e.preventDefault();
        const limits = calculateWidthLimits(containerWidth);
        updateWidth(limits.min, containerWidth);
      } else if (e.key === "End") {
        e.preventDefault();
        const limits = calculateWidthLimits(containerWidth);
        updateWidth(limits.max, containerWidth);
      }
    },
    [chatWidth, containerRef, updateWidth],
  );

  return {
    chatWidth,
    isDragging,
    limits: limitsRef.current,
    handlePointerDown,
    handleKeyDown,
    updateWidth,
  };
}
