import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { MemorySnippetsCard } from "../components/dashboard/MemorySnippetsCard";
import { api } from "../services/api";
import type { MemoryItem } from "../types/api";

const memory = (overrides: Partial<MemoryItem> = {}): MemoryItem => ({
  memory_id: "mem_1",
  category: "PREFERENCE",
  content: "Primary browser is Chrome.",
  importance: 0.9,
  source: "USER_EXPLICIT",
  status: "ACTIVE",
  created_at: "2026-09-07T10:00:00",
  updated_at: "2026-09-07T10:00:00",
  ...overrides,
});

describe("MemorySnippetsCard", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("shows what MJ remembers, most important first", async () => {
    vi.spyOn(api, "getMemories").mockResolvedValue({
      memories: [
        memory({ memory_id: "mem_low", content: "Less important fact.", importance: 0.2 }),
        memory({ memory_id: "mem_high", content: "Primary browser is Chrome.", importance: 0.9 }),
      ],
      total: 2,
    });

    render(<MemorySnippetsCard />);

    await waitFor(() => expect(screen.getByText("Primary browser is Chrome.")).toBeInTheDocument());
    const items = screen.getAllByText(/fact\.|Chrome\./);
    expect(items[0]).toHaveTextContent("Primary browser is Chrome.");
  });

  it("caps the list rather than dumping every memory onto the dashboard", async () => {
    const many = Array.from({ length: 8 }, (_, i) =>
      memory({ memory_id: `mem_${i}`, content: `Fact number ${i}`, importance: i / 10 }),
    );
    vi.spyOn(api, "getMemories").mockResolvedValue({ memories: many, total: many.length });

    render(<MemorySnippetsCard />);

    await waitFor(() => expect(screen.getAllByRole("listitem").length).toBeGreaterThan(0));
    expect(screen.getAllByRole("listitem").length).toBe(4);
  });

  it("says so when nothing is remembered yet", async () => {
    vi.spyOn(api, "getMemories").mockResolvedValue({ memories: [], total: 0 });

    render(<MemorySnippetsCard />);

    await waitFor(() => expect(screen.getByText(/Nothing remembered yet/)).toBeInTheDocument());
  });

  it("degrades quietly instead of breaking the dashboard when the fetch fails", async () => {
    vi.spyOn(api, "getMemories").mockRejectedValue(new Error("Backend offline"));

    render(<MemorySnippetsCard />);

    await waitFor(() => expect(screen.getByText(/Nothing remembered yet/)).toBeInTheDocument());
    expect(screen.queryByText(/Backend offline/)).toBeNull();
  });
});
