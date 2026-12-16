import type { ValidationArtifact } from "../api/types";

/** Shared acceptance verdict: explicit passed wins, then returncode, else null. */
export function validationPassed(
  validation: ValidationArtifact | null | undefined,
): boolean | null {
  if (!validation) {
    return null;
  }
  if (typeof validation.passed === "boolean") {
    return validation.passed;
  }
  if (typeof validation.returncode === "number") {
    return validation.returncode === 0;
  }
  return null;
}
