import type { JingshuAPI } from "../shared/contracts";
declare global {
  interface Window { jingshu?: JingshuAPI }
}
