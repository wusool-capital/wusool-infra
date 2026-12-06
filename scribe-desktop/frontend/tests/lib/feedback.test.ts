import { beforeEach, describe, expect, mock, test } from "bun:test";

const invokeMock = mock(async () => null);

mock.module("@tauri-apps/api/core", () => ({
  invoke: invokeMock,
}));

describe("canSubmitFeedback", () => {
  test("false when category is empty", async () => {
    const { canSubmitFeedback } = await import("../../src/lib/feedback");
    expect(
      canSubmitFeedback({ category: "", message: "hello", submitting: false }),
    ).toBe(false);
  });

  test("false when message is empty", async () => {
    const { canSubmitFeedback } = await import("../../src/lib/feedback");
    expect(
      canSubmitFeedback({ category: "bug", message: "", submitting: false }),
    ).toBe(false);
  });

  test("false when message is whitespace only", async () => {
    const { canSubmitFeedback } = await import("../../src/lib/feedback");
    expect(
      canSubmitFeedback({ category: "bug", message: "   \n  ", submitting: false }),
    ).toBe(false);
  });

  test("false when submitting", async () => {
    const { canSubmitFeedback } = await import("../../src/lib/feedback");
    expect(
      canSubmitFeedback({ category: "bug", message: "hello", submitting: true }),
    ).toBe(false);
  });

  test("false when message exceeds the max length", async () => {
    const { canSubmitFeedback, MAX_FEEDBACK_CHARS } = await import(
      "../../src/lib/feedback"
    );
    expect(
      canSubmitFeedback({
        category: "bug",
        message: "a".repeat(MAX_FEEDBACK_CHARS + 1),
        submitting: false,
      }),
    ).toBe(false);
  });

  test("true for a valid submission", async () => {
    const { canSubmitFeedback } = await import("../../src/lib/feedback");
    expect(
      canSubmitFeedback({ category: "bug", message: "Something broke", submitting: false }),
    ).toBe(true);
  });
});

describe("describeError", () => {
  test("asks to sign in when the server needs a session", async () => {
    const { describeError } = await import("../../src/lib/feedback");
    expect(describeError("sign_in_required")).toBe("Sign in to continue.");
  });

  test("passes any other message through", async () => {
    const { describeError } = await import("../../src/lib/feedback");
    expect(describeError(new Error("Server returned 500."))).toBe("Server returned 500.");
  });
});

describe("submitFeedback", () => {
  beforeEach(() => {
    invokeMock.mockReset();
  });

  test("invokes submit_feedback with the exact arg keys the Rust command expects", async () => {
    const { submitFeedback } = await import("../../src/lib/feedback");
    invokeMock.mockResolvedValueOnce(null);

    await submitFeedback({ category: "bug", message: "It crashed", contact: "me@example.com" });

    expect(invokeMock).toHaveBeenCalledWith("submit_feedback", {
      category: "bug",
      message: "It crashed",
      contact: "me@example.com",
    });
  });
});
