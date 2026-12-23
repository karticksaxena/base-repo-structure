export function getDigest(error: unknown): string | undefined {
  if (typeof error === 'object' && error !== null && 'digest' in error) {
    return typeof error.digest === 'string' ? error.digest : undefined;
  }
  return undefined;
}
