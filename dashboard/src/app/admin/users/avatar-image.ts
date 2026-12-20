export const AVATAR_SIDE = 160;
export const AVATAR_LIMIT_BYTES = 64 * 1024;
const JPEG_PREFIX = 'data:image/jpeg;base64,';
const QUALITIES = [0.85, 0.75, 0.65, 0.55, 0.45, 0.35];

function decodedBytes(dataUrl: string): number {
  const payload = dataUrl.slice(JPEG_PREFIX.length);
  const padding = payload.endsWith('==') ? 2 : payload.endsWith('=') ? 1 : 0;
  return (payload.length / 4) * 3 - padding;
}

export async function shrinkAvatar(file: Blob): Promise<string | null> {
  const url = URL.createObjectURL(file);
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const width = image.naturalWidth || AVATAR_SIDE;
    const height = image.naturalHeight || AVATAR_SIDE;
    const side = Math.min(width, height);
    const canvas = document.createElement('canvas');
    canvas.width = AVATAR_SIDE;
    canvas.height = AVATAR_SIDE;
    const context = canvas.getContext('2d');
    if (!context) {
      return null;
    }
    context.fillStyle = '#ffffff';
    context.fillRect(0, 0, AVATAR_SIDE, AVATAR_SIDE);
    context.imageSmoothingQuality = 'high';
    context.drawImage(image, (width - side) / 2, (height - side) / 2, side, side, 0, 0, AVATAR_SIDE, AVATAR_SIDE);
    for (const quality of QUALITIES) {
      const dataUrl = canvas.toDataURL('image/jpeg', quality);
      if (dataUrl.startsWith(JPEG_PREFIX) && decodedBytes(dataUrl) <= AVATAR_LIMIT_BYTES) {
        return dataUrl;
      }
    }
    return null;
  } catch {
    return null;
  } finally {
    URL.revokeObjectURL(url);
  }
}
