import assert from "node:assert/strict";
import { test } from "node:test";
import { layout, type LineageConcept, type LineageNode } from "./lineage-layout.ts";

const concepts: LineageConcept[] = [
  { id: "a", name: "A", definition: "", family: "architecture" },
  { id: "b", name: "B", definition: "", family: "training" },
];
const node = (id: string, year: number, concept = "a") => ({ id, year, concept }) as LineageNode;

test("later years sit further right", () => {
  const { positions } = layout([node("new", 2020), node("old", 1997)], concepts);
  assert.ok(positions.get("new")!.x > positions.get("old")!.x);
});

test("papers of one family share a band, families do not overlap", () => {
  const { positions, bands } = layout([node("x", 2017), node("y", 2020), node("z", 2017, "b")], concepts);
  const [first, second] = bands;
  for (const id of ["x", "y"]) {
    const y = positions.get(id)!.y;
    assert.ok(y >= first!.top && y < first!.top + first!.height);
  }
  assert.ok(positions.get("z")!.y >= second!.top);
});

test("ten papers in one year and family never share a point", () => {
  const { positions } = layout(Array.from({ length: 10 }, (_, i) => node(`p${i}`, 2024)), concepts);
  assert.equal(new Set([...positions.values()].map((p) => `${p.x},${p.y}`)).size, 10);
});
