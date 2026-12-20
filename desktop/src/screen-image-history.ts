export type ReviewedImage = { blob: Blob; url: string; width: number; height: number };

/** Retains at most one original image while the owner experiments with crops. */
export class ScreenImageHistory {
  private original: ReviewedImage | null = null;
  private sourceDiscarded = false;

  constructor(private readonly revokeUrl: (url: string) => void = (url) => URL.revokeObjectURL(url)) {}

  get canRestore(): boolean { return this.original !== null; }

  /** Inspect the already-retained source without extending its lifetime. */
  getOriginal(): Readonly<ReviewedImage> | null { return this.original; }

  acceptCrop(previous: ReviewedImage): void {
    if (this.sourceDiscarded) this.revokeUrl(previous.url);
    else if (!this.original) this.original = previous;
    else if (previous.url !== this.original.url) this.revokeUrl(previous.url);
  }

  restore(currentUrl: string): ReviewedImage | null {
    if (!this.original) return null;
    const restored = this.original;
    this.original = null;
    if (currentUrl && currentUrl !== restored.url) this.revokeUrl(currentUrl);
    return restored;
  }

  /** Release the retained source without disturbing the current reviewed image. */
  discardOriginal(currentUrl: string): boolean {
    if (!this.original) return false;
    if (this.original.url !== currentUrl) this.revokeUrl(this.original.url);
    this.original = null;
    this.sourceDiscarded = true;
    return true;
  }

  clear(currentUrl: string): void {
    if (currentUrl) this.revokeUrl(currentUrl);
    if (this.original && this.original.url !== currentUrl) this.revokeUrl(this.original.url);
    this.original = null;
    this.sourceDiscarded = false;
  }
}
