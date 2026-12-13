import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { Invitation } from "../api/types";
import { InvitationRow } from "../features/teams/InvitationRow";

let me = { id: "student" };
vi.mock("../app/AuthContext", () => ({ useAuth: () => ({ user: me }) }));

const owner = { id: "owner", display_name: "Olivia", handle: "olivia" };
const student = { id: "student", display_name: "Sam", handle: "sam" };
const inv = (over: Partial<Invitation> = {}): Invitation => ({
  id: "i1", project_id: "p1", project_title: "Fest app", kind: "invite", from_user: owner, candidate: student, owner,
  role: null, message: "", status: "pending", reason: null, created_at: "2026-12-01T10:00:00Z", responded_at: null, ...over,
});
const row = (i: Invitation, box: "received" | "sent") =>
  render(<MemoryRouter><ul><InvitationRow inv={i} box={box} onChange={() => undefined} /></ul></MemoryRouter>);

describe("InvitationRow", () => {
  it("lets the invited student open the sender's profile before answering", () => {
    me = student;
    row(inv(), "received");
    expect(screen.getByRole("link", { name: "View profile" })).toHaveAttribute("href", "/students/owner");
    expect(screen.getByRole("button", { name: "Accept" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Message" })).not.toBeInTheDocument();
  });

  it("after accepting, the student can message the creator but not add themselves", () => {
    me = student;
    row(inv({ status: "accepted" }), "received");
    expect(screen.getByRole("button", { name: "Message" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add to team" })).not.toBeInTheDocument();
    expect(screen.getByText(/creator will decide/)).toBeInTheDocument();
  });

  it("the creator decides on an accepted join request and sees the requester's profile", () => {
    me = owner;
    row(inv({ kind: "request", from_user: student, status: "accepted" }), "received");
    expect(screen.getByRole("link", { name: "View profile" })).toHaveAttribute("href", "/students/student");
    expect(screen.getByRole("button", { name: "Add to team" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Not this time" })).toBeInTheDocument();
  });

  it("a student's own join request points them at the team's creator", () => {
    me = student;
    row(inv({ kind: "request", from_user: student, status: "joined" }), "sent");
    expect(screen.getByRole("link", { name: "View profile" })).toHaveAttribute("href", "/students/owner");
    expect(screen.getByText("on the team")).toBeInTheDocument();
  });
});
