"use client";

import { useEffect, useRef } from "react";
import type { Core, ElementDefinition, LayoutOptions, StylesheetJson } from "cytoscape";
import { EDGE_STYLE, EDGE_TAG, edgeCategory, type GraphEdge, type GraphNode } from "@/lib/graph";

const FONT = '"Pretendard", "Apple SD Gothic Neo", "Malgun Gothic", system-ui, sans-serif';

/** 괄호(성분·수출명)를 뗀 제품 이름, 너무 길면 두 줄까지 */
const productLabel = (label: string) => {
  const base = label.replace(/\(.*?\)/g, "").trim() || label;
  return base.length > 18 ? `${base.slice(0, 18)}…` : base;
};

/** 글자 수로 카드 너비를 잡는다 (한글 기준 약 13px) */
const widthFor = (text: string, min: number, max: number) =>
  Math.max(min, Math.min(max, 28 + Math.min(text.length, 10) * 13));

function elements(nodes: GraphNode[], edges: GraphEdge[]): ElementDefinition[] {
  return [
    ...nodes.map((n) => {
      const drug = n.type === "Drug";
      const label = drug ? productLabel(n.label) : n.label;
      return {
        data: {
          id: n.id,
          label,
          kind: n.type,
          w: drug ? widthFor(label, 96, 168) : widthFor(label, 56, 120) * 0.8,
          involved: n.highlight ? 1 : 0,
          unmapped: n.mapping_status && n.mapping_status !== "RESOLVED" ? 1 : 0,
        },
      };
    }),
    ...edges.map((e) => {
      const category = edgeCategory(e);
      const style = EDGE_STYLE[category];
      return {
        data: {
          id: e.id,
          source: e.source,
          target: e.target,
          color: style.color,
          width: style.width,
          line: style.line,
          interaction: e.kind === "interaction" ? 1 : 0,
          tag: e.kind === "interaction" ? EDGE_TAG[category] : "",
        },
      };
    }),
  ];
}

const STYLE: StylesheetJson = [
  {
    selector: "node",
    style: {
      "font-family": FONT,
      color: "#2d312e",
      label: "data(label)",
      "text-valign": "center",
      "text-halign": "center",
      "text-wrap": "wrap",
      "text-max-width": "150px",
      "line-height": 1.25,
    },
  },
  {
    selector: 'node[kind = "Drug"]',
    style: {
      shape: "round-rectangle",
      width: "data(w)",
      height: 44,
      "font-size": 12,
      "font-weight": 600,
      "background-color": "#ffffff",
      "border-width": 1.5,
      "border-color": "#c9cfc2",
    },
  },
  {
    selector: 'node[kind = "Drug"][involved = 1]',
    style: { "border-width": 2.5, "border-color": "#356e2c", "background-color": "#f3f8ef" },
  },
  {
    selector: "node[unmapped = 1]",
    style: { "border-style": "dashed", "border-color": "#9aa09a", color: "#5f665f" },
  },
  {
    selector: 'node[kind = "Ingredient"]',
    style: {
      shape: "round-rectangle",
      width: "data(w)",
      height: 22,
      "font-size": 10,
      "background-color": "#fff6cc",
      "border-width": 1,
      "border-color": "#ffc700",
    },
  },
  {
    selector: "edge",
    style: {
      width: "data(width)",
      "line-color": "data(color)",
      "line-style": "data(line)" as never,
      "curve-style": "bezier",
      "line-cap": "round",
    },
  },
  {
    selector: "edge[interaction = 0]",
    style: { width: 1, "line-color": "#d5d9cf", "target-arrow-shape": "none", opacity: 0.9 },
  },
  {
    selector: "edge[interaction = 1]",
    style: {
      label: "data(tag)",
      "font-family": FONT,
      "font-size": 10,
      "font-weight": 600,
      color: "data(color)",
      "text-background-color": "#ffffff",
      "text-background-opacity": 1,
      "text-background-padding": "3px",
      "text-background-shape": "roundrectangle",
      "text-border-width": 1,
      "text-border-color": "data(color)",
      "text-border-opacity": 1,
    },
  },
  { selector: "edge:selected", style: { width: 7, "z-index": 10 } },
  { selector: "node:selected", style: { "border-width": 3, "border-color": "#ffc700" } },
  { selector: "core", style: { "active-bg-opacity": 0, "selection-box-opacity": 0 } as never },
  { selector: "*", style: { "overlay-opacity": 0 } as never },
];

function layoutFor(nodes: GraphNode[]): LayoutOptions {
  const drugs = nodes.filter((n) => n.type === "Drug").length;
  const ingredients = nodes.length - drugs;
  if (ingredients === 0) {
    // 제품만: 원 위에 고르게 (약 2~4개에서 겹침 없음)
    return {
      name: "circle",
      padding: 48,
      avoidOverlap: true,
      spacingFactor: drugs <= 2 ? 0.7 : 1.1,
    };
  }
  return {
    name: "cose",
    animate: false,
    padding: 40,
    nodeRepulsion: () => 22000,
    idealEdgeLength: (e) => (e.data("interaction") ? 200 : 70),
    nodeOverlap: 20,
    componentSpacing: 80,
    randomize: false,
  } as LayoutOptions;
}

/**
 * Cytoscape 캔버스. 확대·이동(터치 포함)은 Cytoscape 기본 동작.
 * 상호작용 간선을 누르면 onSelectEdge(id), 빈 곳을 누르면 onSelectEdge(null).
 */
export function CytoscapeGraph({
  nodes,
  edges,
  selectedId,
  onSelectEdge,
}: {
  nodes: GraphNode[];
  edges: GraphEdge[];
  selectedId?: string | null;
  onSelectEdge: (id: string | null) => void;
}) {
  const box = useRef<HTMLDivElement | null>(null);
  const cyRef = useRef<Core | null>(null);
  const onSelect = useRef(onSelectEdge);
  useEffect(() => {
    onSelect.current = onSelectEdge;
  }, [onSelectEdge]);

  useEffect(() => {
    let cancelled = false;
    void import("cytoscape").then(({ default: cytoscape }) => {
      if (cancelled || !box.current) return;
      const cy = cytoscape({
        container: box.current,
        elements: elements(nodes, edges),
        style: STYLE,
        layout: layoutFor(nodes),
        minZoom: 0.4,
        maxZoom: 2.5,
        wheelSensitivity: 0.3,
        boxSelectionEnabled: false,
        autoungrabify: false,
      });
      cy.on("tap", "edge[interaction = 1]", (evt) => onSelect.current(evt.target.id()));
      cy.on("tap", (evt) => {
        if (evt.target === cy) onSelect.current(null);
      });
      cy.ready(() => cy.fit(undefined, 40));
      cyRef.current = cy;
    });
    return () => {
      cancelled = true;
      cyRef.current?.destroy();
      cyRef.current = null;
    };
  }, [nodes, edges]);

  // 목록에서 고른 간선을 캔버스에서도 선택 표시
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.elements().unselect();
    if (selectedId) cy.getElementById(selectedId).select();
  }, [selectedId]);

  return (
    <div
      ref={box}
      role="img"
      aria-label="약물 상호작용 그래프 (확대·이동 가능, 아래 목록에 같은 내용)"
      style={{ width: "100%", height: "100%" }}
    />
  );
}
