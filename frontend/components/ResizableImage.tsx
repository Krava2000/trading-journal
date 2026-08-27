"use client";
import { Node, mergeAttributes } from "@tiptap/core";
import { NodeViewWrapper, ReactNodeViewRenderer, type NodeViewProps } from "@tiptap/react";
import { useState, useCallback, useRef, useEffect } from "react";
import { AlignLeft, AlignCenter, AlignRight, Trash2, GripVertical } from "lucide-react";

// Extend TipTap's Commands interface to include our custom setImage command
declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    resizableImage: {
      setImage: (options: { src: string; alt?: string; width?: string; align?: string }) => ReturnType;
    };
  }
}

// ── Node View Component ─────────────────────────────────────────────────────
function ImageNodeView({ node, updateAttributes, deleteNode, selected }: NodeViewProps) {
  const { src, width, align } = node.attrs;
  const containerRef = useRef<HTMLDivElement>(null);
  const [resizing, setResizing] = useState(false);
  const [showToolbar, setShowToolbar] = useState(false);
  const startX = useRef(0);
  const startW = useRef(0);

  const onPointerDown = useCallback((e: React.PointerEvent) => {
    e.preventDefault();
    e.stopPropagation();
    (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
    setResizing(true);
    startX.current = e.clientX;
    startW.current = containerRef.current?.offsetWidth ?? (parseInt(width) || 400);
  }, [width]);

  useEffect(() => {
    if (!resizing) return;
    const onMove = (e: PointerEvent) => {
      const diff = e.clientX - startX.current;
      const newW = Math.max(100, startW.current + diff);
      updateAttributes({ width: `${newW}px` });
    };
    const onUp = () => setResizing(false);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
  }, [resizing, updateAttributes]);

  const justify = align === "center" ? "center" : align === "right" ? "flex-end" : "flex-start";

  return (
    <NodeViewWrapper
      className="relative my-2"
      style={{ display: "flex", justifyContent: justify }}
    >
      <div
        ref={containerRef}
        className="relative inline-block group"
        style={{ width: width || "auto", maxWidth: "100%" }}
        onMouseEnter={() => setShowToolbar(true)}
        onMouseLeave={() => !resizing && setShowToolbar(false)}
        data-drag-handle
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={src}
          alt=""
          className={`w-full h-auto rounded-lg ${selected ? "ring-2 ring-blue-500" : ""}`}
          draggable={false}
        />

        {/* Resize handle — bottom right */}
        <div
          onPointerDown={onPointerDown}
          className="absolute bottom-0 right-0 w-4 h-4 cursor-se-resize bg-blue-500 rounded-tl-md opacity-0 group-hover:opacity-80 transition-opacity"
          style={{ touchAction: "none" }}
        />
        {/* Resize handle — bottom left (for shrinking from left) */}

        {/* Toolbar */}
        {(showToolbar || selected) && (
          <div className="absolute -top-9 left-1/2 -translate-x-1/2 flex items-center gap-0.5 bg-gray-800 border border-gray-700 rounded-lg px-1 py-0.5 shadow-xl z-10">
            <button
              type="button"
              onClick={() => updateAttributes({ align: "left" })}
              className={`p-1 rounded transition-colors ${align === "left" || !align ? "bg-blue-600 text-white" : "text-gray-400 hover:text-white"}`}
            >
              <AlignLeft size={14} />
            </button>
            <button
              type="button"
              onClick={() => updateAttributes({ align: "center" })}
              className={`p-1 rounded transition-colors ${align === "center" ? "bg-blue-600 text-white" : "text-gray-400 hover:text-white"}`}
            >
              <AlignCenter size={14} />
            </button>
            <button
              type="button"
              onClick={() => updateAttributes({ align: "right" })}
              className={`p-1 rounded transition-colors ${align === "right" ? "bg-blue-600 text-white" : "text-gray-400 hover:text-white"}`}
            >
              <AlignRight size={14} />
            </button>
            <div className="w-px h-4 bg-gray-700 mx-0.5" />
            <button
              type="button"
              onClick={deleteNode}
              className="p-1 rounded text-gray-400 hover:text-red-400 transition-colors"
            >
              <Trash2 size={14} />
            </button>
          </div>
        )}
      </div>
    </NodeViewWrapper>
  );
}

// ── TipTap Extension ────────────────────────────────────────────────────────
export const ResizableImage = Node.create({
  name: "resizableImage",
  group: "block",
  atom: true,
  draggable: true,

  addAttributes() {
    return {
      src: { default: null },
      alt: { default: null },
      width: { default: null },
      align: { default: "left" },
    };
  },

  parseHTML() {
    return [{
      tag: "img[src]",
      getAttrs(node) {
        const el = node as HTMLElement;
        return {
          src: el.getAttribute("src"),
          alt: el.getAttribute("alt"),
          width: el.getAttribute("data-width"),
          align: el.getAttribute("data-align") || "left",
        };
      },
    }];
  },

  renderHTML({ HTMLAttributes }) {
    const { align, width, ...rest } = HTMLAttributes;
    const style = [
      width ? `width: ${width}` : "",
      "max-width: 100%",
      "border-radius: 8px",
    ].filter(Boolean).join("; ");

    const wrapperStyle = [
      "display: flex",
      align === "center" ? "justify-content: center" : align === "right" ? "justify-content: flex-end" : "justify-content: flex-start",
    ].join("; ");

    return ["div", { style: wrapperStyle }, ["img", mergeAttributes(rest, {
      style,
      draggable: "false",
      "data-width": width || "",
      "data-align": align || "left",
    })]];
  },

  addNodeView() {
    return ReactNodeViewRenderer(ImageNodeView);
  },

  addCommands() {
    return {
      setImage: (options: { src: string; alt?: string; width?: string; align?: string }) => ({ commands }) => {
        return commands.insertContent({
          type: this.name,
          attrs: options,
        });
      },
    };
  },
});

export default ResizableImage;
