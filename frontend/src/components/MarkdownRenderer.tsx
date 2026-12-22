"use client";

import {
  Children,
  cloneElement,
  isValidElement,
  memo,
  useMemo,
  useRef,
  type ReactElement,
  type ReactNode,
} from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { openTradeLink } from "@/lib/api";
import {
  type PassiveNodeAction,
  type PassiveNodeHighlight,
  type PassiveNodeLookup,
  type SectionIntent,
  getSectionIntentAtOffset,
  parseHeadingSections,
  resolveMatchedNodeWithAction,
} from "@/lib/passiveTreeLookup";

interface MarkdownRendererProps {
  content: string;
  passiveLookup?: PassiveNodeLookup | null;
  allocatedNodeIds?: ReadonlySet<string>;
  allocatedDistances?: ReadonlyMap<string, number>;
  pinnedPassiveNodeId?: string | null;
  isTreeTabOpen?: boolean;
  onHoverPassiveNode?: (highlight: PassiveNodeHighlight | null) => void;
  onClickPassiveNode?: (highlight: PassiveNodeHighlight) => void;
}

const REMARK_PLUGINS = [remarkGfm];

const BASE_MARKDOWN_COMPONENTS: Components = {
  a: ({ href, children }) => (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      onClick={(e) => void openTradeLink(e, href)}
    >
      {children}
    </a>
  ),
};

interface LinkifyContext {
  lookup: PassiveNodeLookup;
  allocatedIds?: ReadonlySet<string>;
  allocatedDistances?: ReadonlyMap<string, number>;
  pinnedNodeId?: string | null;
  isTreeTabOpen?: boolean;
  sectionIntent: SectionIntent;
  onHover?: (highlight: PassiveNodeHighlight | null) => void;
  onClick?: (highlight: PassiveNodeHighlight) => void;
  beforeText: string;
}

function actionStyles(action: PassiveNodeAction, isPinned: boolean): string {
  if (action === "remove") {
    return isPinned
      ? "bg-rose-500/20 text-rose-200 decoration-rose-400"
      : "text-rose-200/95 decoration-rose-400/70 hover:bg-rose-500/15 hover:text-rose-100";
  }
  if (action === "add") {
    return isPinned
      ? "bg-emerald-500/20 text-emerald-200 decoration-emerald-400"
      : "text-emerald-200/95 decoration-emerald-400/70 hover:bg-emerald-500/15 hover:text-emerald-100";
  }
  return isPinned
    ? "bg-[#dfba78]/20 text-[#f8e3b0] decoration-[#dfba78]"
    : "text-[#f0d290] decoration-[#dfba78]/65 hover:bg-[#dfba78]/15 hover:text-[#fae6b6]";
}

function actionDot(action: PassiveNodeAction): string {
  if (action === "remove") return "bg-rose-400";
  if (action === "add") return "bg-emerald-400";
  return "bg-[#f0c665]";
}

function extractPlainText(node: ReactNode): string {
  if (typeof node === "string") return node;
  if (typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(extractPlainText).join("");
  if (isValidElement(node)) {
    const el = node as ReactElement<{ children?: ReactNode }>;
    return extractPlainText(el.props?.children);
  }
  return "";
}

function linkifyTextSegment(
  text: string,
  followingText: string,
  ctx: LinkifyContext,
  inEmphasis: boolean,
  keyPrefix: string
): ReactNode {
  const regex = ctx.lookup.regex;
  if (!regex || !text) {
    ctx.beforeText = (ctx.beforeText + text).slice(-140);
    return text;
  }

  regex.lastIndex = 0;
  let lastIdx = 0;
  let match: RegExpExecArray | null;
  let nodes: ReactNode[] | null = null;
  let matchCount = 0;

  while ((match = regex.exec(text)) !== null) {
    const matchedStr = match[0];
    const start = match.index;
    const prefix = text.slice(lastIdx, start);
    const contextBefore = (ctx.beforeText + prefix).slice(-140);
    const afterInSegment = text.slice(start + matchedStr.length);
    const contextAfter = (afterInSegment + followingText).slice(0, 32);

    const resolvedMatch = resolveMatchedNodeWithAction(
      ctx.lookup,
      matchedStr,
      contextBefore,
      contextAfter,
      ctx.sectionIntent,
      ctx.allocatedIds,
      ctx.allocatedDistances,
      inEmphasis
    );
    if (!resolvedMatch) continue;

    const { node: resolved, nodes: resolvedNodes, action } = resolvedMatch;

    if (!nodes) nodes = [];
    if (start > lastIdx) {
      nodes.push(prefix);
    }
    ctx.beforeText = contextBefore;

    const isPinned = ctx.pinnedNodeId === resolved.id;
    const typeLabel =
      resolved.t === "keystone"
        ? "Keystone"
        : resolved.t === "notable"
        ? "Notable"
        : resolved.t === "jewel"
        ? "Jewel Socket"
        : "Small Passive";
    const countSuffix =
      resolvedNodes.length > 1 ? ` × ${resolvedNodes.length}` : "";
    const statusLabel =
      action === "remove"
        ? `Allocated${countSuffix} — remove`
        : action === "add"
        ? "Unallocated — add"
        : `Allocated${countSuffix}`;
    const tooltipLines = [
      `${resolved.n} (${typeLabel} • ${statusLabel})`,
      ...resolved.s.slice(0, 4).map((s) => `• ${s}`),
      isPinned
        ? "Click again to unpin"
        : ctx.isTreeTabOpen
        ? "Hover to highlight • Click to pin"
        : "Click to highlight on Passive Tree",
    ];

    const highlight: PassiveNodeHighlight = {
      node: resolved,
      nodes: resolvedNodes,
      action,
    };

    nodes.push(
      <button
        key={`${keyPrefix}-pnode-${matchCount++}-${resolved.id}`}
        type="button"
        title={tooltipLines.join("\n")}
        onMouseEnter={() => ctx.onHover?.(highlight)}
        onMouseLeave={() => ctx.onHover?.(null)}
        onFocus={() => ctx.onHover?.(highlight)}
        onBlur={() => ctx.onHover?.(null)}
        onMouseDown={(e) => e.preventDefault()}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          ctx.onClick?.({ ...highlight, pinned: true });
        }}
        className={`inline items-baseline rounded-sm px-0.5 font-inherit underline decoration-dotted underline-offset-[3px] transition-colors cursor-pointer ${actionStyles(
          action,
          isPinned
        )}`}
      >
        <span
          aria-hidden="true"
          className={`mr-1 inline-block h-1.5 w-1.5 rounded-full align-middle ${actionDot(
            action
          )}`}
        />
        {matchedStr}
      </button>
    );

    ctx.beforeText = (ctx.beforeText + matchedStr).slice(-140);
    lastIdx = start + matchedStr.length;
  }

  if (!nodes) {
    ctx.beforeText = (ctx.beforeText + text).slice(-140);
    return text;
  }

  if (lastIdx < text.length) {
    const tail = text.slice(lastIdx);
    nodes.push(tail);
    ctx.beforeText = (ctx.beforeText + tail).slice(-140);
  }

  return nodes;
}

const SKIP_TAGS = new Set(["a", "pre", "code", "button", "script", "style"]);
const EMPHASIS_TAGS = new Set(["strong", "b", "em", "i"]);

function linkifyChildren(
  children: ReactNode,
  ctx: LinkifyContext,
  inEmphasis = false,
  keyPrefix = "r",
  trailingFromParent = ""
): ReactNode {
  const arr = Children.toArray(children);
  return arr.map((child, idx) => {
    const nextSiblingText =
      idx + 1 < arr.length
        ? extractPlainText(arr[idx + 1]).slice(0, 32)
        : trailingFromParent;

    if (typeof child === "string") {
      return linkifyTextSegment(
        child,
        nextSiblingText,
        ctx,
        inEmphasis,
        `${keyPrefix}-${idx}`
      );
    }
    if (typeof child === "number" || child == null || typeof child === "boolean") {
      return child;
    }
    if (isValidElement(child)) {
      const el = child as ReactElement<{ children?: ReactNode }>;
      const tag = typeof el.type === "string" ? el.type.toLowerCase() : "";
      if (SKIP_TAGS.has(tag)) {
        return el;
      }
      if (el.props && el.props.children !== undefined) {
        const nextEmphasis = inEmphasis || EMPHASIS_TAGS.has(tag);
        const nextChildren = linkifyChildren(
          el.props.children,
          ctx,
          nextEmphasis,
          `${keyPrefix}-${idx}`,
          nextSiblingText
        );
        return cloneElement(el, { key: el.key ?? `${keyPrefix}-el-${idx}` }, nextChildren);
      }
    }
    return child;
  });
}

const MarkdownRenderer = memo(function MarkdownRenderer({
  content,
  passiveLookup,
  allocatedNodeIds,
  allocatedDistances,
  pinnedPassiveNodeId,
  isTreeTabOpen,
  onHoverPassiveNode,
  onClickPassiveNode,
}: MarkdownRendererProps) {
  const headingSections = useMemo(
    () => (passiveLookup?.regex ? parseHeadingSections(content) : []),
    [content, passiveLookup]
  );

  // Keep latest render state in a ref so ReactMarkdown `components` keep a stable
  // identity and never unmount/remount DOM blocks (which would jump chat scroll).
  const stateRef = useRef({
    passiveLookup,
    headingSections,
    allocatedNodeIds,
    allocatedDistances,
    pinnedPassiveNodeId,
    isTreeTabOpen,
    onHoverPassiveNode,
    onClickPassiveNode,
  });
  stateRef.current = {
    passiveLookup,
    headingSections,
    allocatedNodeIds,
    allocatedDistances,
    pinnedPassiveNodeId,
    isTreeTabOpen,
    onHoverPassiveNode,
    onClickPassiveNode,
  };

  const hasLookup = Boolean(passiveLookup?.regex);

  const components = useMemo<Components>(() => {
    if (!hasLookup) return BASE_MARKDOWN_COMPONENTS;

    const wrapBlock = (Tag: "p" | "li" | "td" | "th" | "blockquote" | "h2" | "h3") => {
      const BlockComponent = ({
        children,
        node,
      }: {
        children?: ReactNode;
        node?: { position?: { start?: { offset?: number } } };
      }) => {
        const s = stateRef.current;
        if (!s.passiveLookup?.regex) return <Tag>{children}</Tag>;
        const offset = node?.position?.start?.offset;
        const sectionIntent = getSectionIntentAtOffset(s.headingSections, offset);
        const ctx: LinkifyContext = {
          lookup: s.passiveLookup,
          allocatedIds: s.allocatedNodeIds,
          allocatedDistances: s.allocatedDistances,
          pinnedNodeId: s.pinnedPassiveNodeId,
          isTreeTabOpen: s.isTreeTabOpen,
          sectionIntent,
          onHover: s.onHoverPassiveNode,
          onClick: s.onClickPassiveNode,
          beforeText: "",
        };
        return <Tag>{linkifyChildren(children, ctx)}</Tag>;
      };
      return BlockComponent;
    };

    return {
      ...BASE_MARKDOWN_COMPONENTS,
      p: wrapBlock("p"),
      li: wrapBlock("li"),
      td: wrapBlock("td"),
      th: wrapBlock("th"),
      blockquote: wrapBlock("blockquote"),
      h2: wrapBlock("h2"),
      h3: wrapBlock("h3"),
    };
  }, [hasLookup]);

  return (
    <div className="poe-markdown text-sm sm:text-[15px] text-zinc-200">
      <ReactMarkdown remarkPlugins={REMARK_PLUGINS} components={components}>
        {content}
      </ReactMarkdown>
    </div>
  );
});

export default MarkdownRenderer;
