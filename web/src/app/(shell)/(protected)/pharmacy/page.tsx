import { Suspense } from "react";
import { PharmacyScreen } from "@/components/pharmacy/PharmacyScreen";

export default function PharmacyPage() {
  return (
    <Suspense>
      <PharmacyScreen />
    </Suspense>
  );
}
