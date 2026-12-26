import data from "../data/a2ProcessUnit.json";
import type { A2ProcessUnitData } from "./a2Schema";

// JSON imports widen discriminants and infer absent dictionary keys as undefined.
// Validate the authored data at build-test time in a2Schema.test.ts.
export const processUnit = data as unknown as A2ProcessUnitData;
