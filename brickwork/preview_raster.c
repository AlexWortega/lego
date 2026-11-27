/* Draw an indexed mesh into a shared z-buffer; larger camera depth is nearer. */
#include <math.h>
#include <stdint.h>

void draw_mesh(int width, int height, uint8_t *image, float *depth,
               const float *vertices, const int32_t *faces, int count,
               const uint8_t *colors, const float *offset, float scale) {
    for (int i = 0; i < count; i++, faces += 3, colors += 3) {
        const float *a = vertices + 3 * faces[0];
        const float *b = vertices + 3 * faces[1];
        const float *c = vertices + 3 * faces[2];
        float ax = a[0] * scale + offset[0], ay = a[1] * scale + offset[1];
        float bx = (b[0] - a[0]) * scale, by = (b[1] - a[1]) * scale;
        float cx = (c[0] - a[0]) * scale, cy = (c[1] - a[1]) * scale;
        float area = bx * cy - by * cx;
        if (fabsf(area) < 1e-7f) continue;
        int left = fmaxf(0, floorf(ax + fminf(0, fminf(bx, cx))));
        int right = fminf(width - 1, ceilf(ax + fmaxf(0, fmaxf(bx, cx))));
        int top = fmaxf(0, floorf(ay + fminf(0, fminf(by, cy))));
        int bottom = fminf(height - 1, ceilf(ay + fmaxf(0, fmaxf(by, cy))));
        for (int y = top; y <= bottom; y++) {
            for (int x = left; x <= right; x++) {
                float dx = x + 0.5f - ax, dy = y + 0.5f - ay;
                float u = (dx * cy - dy * cx) / area;
                float v = (bx * dy - by * dx) / area;
                if (u < 0 || v < 0 || u + v > 1) continue;
                int pixel = y * width + x;
                float z = offset[2] + a[2] + u * (b[2] - a[2]) + v * (c[2] - a[2]);
                if (z < depth[pixel]) continue;
                depth[pixel] = z;
                for (int channel = 0; channel < 3; channel++)
                    image[3 * pixel + channel] = colors[channel];
            }
        }
    }
}
