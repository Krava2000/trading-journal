import React from "react";
import { render, screen, fireEvent } from "@testing-library/react";
import ConfluencesPage from "@/app/dashboard/confluences/page";

jest.mock("@/lib/useT", () => ({
  useT: () => {
    const { translations } = jest.requireActual<typeof import("@/lib/i18n")>("@/lib/i18n");
    return (key: string) => translations.ru[key] || key;
  },
}));

jest.mock("@/components/ui/confirm-dialog", () => ({ useConfirm: () => jest.fn() }));

const mockReorder = jest.fn();
const mockUpdate = jest.fn();
const mockAdd = jest.fn();

jest.mock("@/lib/queries", () => ({
  useConfluences: () => ({ data: [{
    id: 7, name: "FVG", description: null, color: "#8B5CF6", created_at: "",
    check_items: [
      { id: 1, name: "First", order_index: 0 },
      { id: 2, name: "Second", order_index: 1 },
      { id: 3, name: "Third", order_index: 2 },
    ],
  }] }),
  useCreateConfluence: () => ({ mutate: jest.fn() }),
  useUpdateConfluence: () => ({ mutate: jest.fn() }),
  useDeleteConfluence: () => ({ mutate: jest.fn() }),
  useAddCheckItem: () => ({ mutate: mockAdd }),
  useUpdateCheckItem: () => ({ mutate: mockUpdate }),
  useReorderCheckItems: () => ({ mutate: mockReorder }),
  useDeleteCheckItem: () => ({ mutate: jest.fn() }),
}));

function openChecklist() {
  render(<ConfluencesPage />);
  fireEvent.click(screen.getByText("Чеклист"));
}

beforeEach(() => { mockReorder.mockClear(); mockUpdate.mockClear(); mockAdd.mockClear(); });

describe("Setups page checklist", () => {
  it("moves an item down by swapping it with its neighbour", () => {
    openChecklist();
    fireEvent.click(screen.getAllByLabelText("Переместить ниже")[0]);
    expect(mockReorder).toHaveBeenCalledWith({ confluenceId: 7, itemIds: [2, 1, 3] });
  });

  it("moves an item up", () => {
    openChecklist();
    fireEvent.click(screen.getAllByLabelText("Переместить выше")[2]);
    expect(mockReorder).toHaveBeenCalledWith({ confluenceId: 7, itemIds: [1, 3, 2] });
  });

  it("disables up on the first item and down on the last", () => {
    openChecklist();
    expect(screen.getAllByLabelText("Переместить выше")[0]).toBeDisabled();
    expect(screen.getAllByLabelText("Переместить ниже")[2]).toBeDisabled();
  });

  it("renames an item inline on Enter, trimmed", () => {
    openChecklist();
    fireEvent.click(screen.getAllByLabelText("Редактировать пункт")[1]);
    const input = screen.getByDisplayValue("Second");
    fireEvent.change(input, { target: { value: "  Second v2  " } });
    fireEvent.keyDown(input, { key: "Enter" });
    fireEvent.blur(input); // a trailing blur must not save a second time
    expect(mockUpdate).toHaveBeenCalledTimes(1);
    expect(mockUpdate).toHaveBeenCalledWith({ itemId: 2, name: "Second v2" });
  });

  it("starts editing on double-click and cancels on Escape", () => {
    openChecklist();
    fireEvent.doubleClick(screen.getByText("Third"));
    const input = screen.getByDisplayValue("Third");
    fireEvent.change(input, { target: { value: "Changed" } });
    fireEvent.keyDown(input, { key: "Escape" });
    fireEvent.blur(input); // nor may the blur after Esc
    expect(mockUpdate).not.toHaveBeenCalled();
    expect(screen.getByText("Third")).toBeInTheDocument();
  });

  it("does not save an empty name", () => {
    openChecklist();
    fireEvent.click(screen.getAllByLabelText("Редактировать пункт")[0]);
    const input = screen.getByDisplayValue("First");
    fireEvent.change(input, { target: { value: "   " } });
    fireEvent.blur(input);
    expect(mockUpdate).not.toHaveBeenCalled();
    expect(screen.getByText("First")).toBeInTheDocument();
  });

  it("adds an item without sending order_index", () => {
    openChecklist();
    const input = screen.getByPlaceholderText("Добавить пункт...");
    fireEvent.change(input, { target: { value: "Fourth" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(mockAdd.mock.calls[0][0]).toEqual({ confluenceId: 7, name: "Fourth" });
  });
});
