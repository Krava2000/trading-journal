import { create } from "zustand";

interface MentorState {
  viewingStudentId: number | null;
  viewingStudentName: string | null;
  viewingStudentPlan: string;
  // True when an admin (not a real mentor) is viewing. Unlocks PRO-gated
  // screens for the session and switches the banner's exit back to /admin.
  isAdminView: boolean;
  setViewingStudent: (id: number | null, name?: string | null, plan?: string, isAdmin?: boolean) => void;
  clearViewing: () => void;
}

export const useMentorStore = create<MentorState>((set) => ({
  viewingStudentId: null,
  viewingStudentName: null,
  viewingStudentPlan: "free",
  isAdminView: false,
  setViewingStudent: (id, name = null, plan = "free", isAdmin = false) =>
    set({ viewingStudentId: id, viewingStudentName: name, viewingStudentPlan: plan, isAdminView: isAdmin }),
  clearViewing: () =>
    set({ viewingStudentId: null, viewingStudentName: null, viewingStudentPlan: "free", isAdminView: false }),
}));
