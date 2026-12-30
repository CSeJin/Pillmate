import { Suspense } from "react";
import { GraphScreen } from "@/components/graph/GraphScreen";

export default function GraphPage() {
  return (
    <Suspense>
      <GraphScreen />
    </Suspense>
  );
}
