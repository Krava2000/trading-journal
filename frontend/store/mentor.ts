import { create } from "zustand";

interface MentorState {
  viewingStudentId: number | null;
  viewingStudentName: string | null;
  viewingStudentPlan: string;
  setViewingStudent: (id: number | null, name?: string | null, plan?: string) => void;
  clearViewing: () => void;
}

export const useMentorStore = create<MentorState>((set) => ({
  viewingStudentId: null,
  viewingStudentName: null,
  viewingStudentPlan: "free",
  setViewingStudent: (id, name = null, plan = "free") =>
    set({ viewingStudentId: id, viewingStudentName: name, viewingStudentPlan: plan }),
  clearViewing: () =>
    set({ viewingStudentId: null, viewingStudentName: null, viewingStudentPlan: "free" }),
}));
