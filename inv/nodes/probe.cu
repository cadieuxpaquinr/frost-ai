// NV12 or high byte of P010 luma. Match OpenCV INTER_AREA for integer reductions and
// INTER_LINEAR with its fixed-point coefficients for the motion signature.
using byte = unsigned char;
extern "C" __global__ void resize_luma(const byte *y, int pitch, int w, int h,
                                       int scale, int step, int motion_w, byte *out) {
  int i = blockIdx.x * blockDim.x + threadIdx.x;
  int width = w / scale, count = width * (h / scale);
  if (i < count) {
    int sum = 0;
    const byte *p = y + (i / width * pitch + i % width * step) * scale;
    for (int r = 0; r < scale; ++r)
      for (int c = 0; c < scale; ++c)
        sum += p[r * pitch + c * step];
    out[i] = __float2int_rn(sum * (1.f / (scale * scale)));
  }
  if (i >= 200 * 120)
    return;
  int motion_h = 24000 / motion_w;
  float x = (float)(((i % motion_w) + 0.5) * (w / (double)motion_w) - 0.5);
  float v = (float)(((i / motion_w) + 0.5) * (h / (double)motion_h) - 0.5);
  int a = __float2int_rn((x - (int)x) * 2048);
  int b = __float2int_rn((v - (int)v) * 2048);
  const byte *p = y + (int)v * pitch + (int)x * step;
  int top = (p[0] * (2048 - a) + p[step] * a) >> 4;
  int bottom = (p[pitch] * (2048 - a) + p[pitch + step] * a) >> 4;
  out[count + i] = (((top * (2048 - b)) >> 16) + ((bottom * b) >> 16) + 2) >> 2;
}

// Accumulate integer moments of Laplacian and Sobel responses. One row
// of partial sums per warp keeps squares within signed 32-bit range.
extern "C" __global__ void moments(const byte *src, int width, int height,
                                   int *out) {
  int i = blockIdx.x * blockDim.x + threadIdx.x;
  int values[6] = {};
  if (i < width * height) {
    int x = i % width, y = i / width;
    int l = x ? -1 : 1, r = x + 1 < width ? 1 : -1;
    int u = y ? -width : width, d = y + 1 < height ? width : -width;
    const byte *p = src + i;
    int lap = p[l] + p[r] + p[u] + p[d] - 4 * p[0];
    int dx = p[u + r] - p[u + l] + 2 * (p[r] - p[l]) + p[d + r] - p[d + l];
    int dy = p[d + l] - p[u + l] + 2 * (p[d] - p[u]) + p[d + r] - p[u + r];
    values[0] = lap;
    values[1] = dx;
    values[2] = dy;
    values[3] = lap * lap;
    values[4] = dx * dx;
    values[5] = dy * dy;
  }
#pragma unroll
  for (int k = 0; k < 6; ++k) {
    for (int n = 16; n; n >>= 1)
      values[k] += __shfl_down_sync(0xffffffff, values[k], n);
    if (i % 32 == 0)
      out[i / 32 * 6 + k] = values[k];
  }
}
