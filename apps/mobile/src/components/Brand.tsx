import { ScanLine } from "lucide-react";

export default function Brand() {
  return (
    <div className="brand">
      <span className="brand-mark"><ScanLine size={21} aria-hidden="true" /></span>
      <span>Inventory<span className="brand-accent">AI</span></span>
    </div>
  );
}
