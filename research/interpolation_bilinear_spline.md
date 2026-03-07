# Bilinear and Spline Interpolation

Interpolation is the problem of estimating values at arbitrary points given a set of known values on a discrete grid. For SAR geocoding this means: given lat/lon at ~20×20 GCP positions, estimate lat/lon at every one of the millions of pixels in between.

---

## 1. Bilinear Interpolation

### Concept

Bilinear interpolation works on a **rectangular grid**. To estimate a value at point `(x, y)`, you find the four surrounding grid points and do **linear interpolation twice** — once along x and once along y.

```
Q11 -------- Q21
 |     P      |
 |   (x,y)   |
Q12 -------- Q22
```

Where `Q11 = f(x1, y1)`, `Q21 = f(x2, y1)`, `Q12 = f(x1, y2)`, `Q22 = f(x2, y2)`.

### Formula

Define the normalized position within the cell:

```
tx = (x - x1) / (x2 - x1)    ∈ [0, 1]
ty = (y - y1) / (y2 - y1)    ∈ [0, 1]
```

Then interpolate along x at both y-levels:

```
f(x, y1) ≈ (1 - tx) · Q11 + tx · Q21
f(x, y2) ≈ (1 - tx) · Q12 + tx · Q22
```

Then interpolate along y:

```
f(x, y) ≈ (1 - ty) · f(x, y1) + ty · f(x, y2)
```

Expanding into a single expression:

```
f(x, y) = (1-tx)(1-ty)·Q11 + tx(1-ty)·Q21 + (1-tx)ty·Q12 + tx·ty·Q22
```

Or in matrix form:

```
f(x, y) = [1-tx, tx] · | Q11  Q12 | · | 1-ty |
                        | Q21  Q22 |   |  ty  |
```

### Properties

- **C0 continuous**: the function is continuous, but the first derivative is discontinuous at grid cell boundaries (the surface has visible "kinks").
- **Local**: only the 4 nearest neighbours affect the result.
- **Fast**: O(1) per query after O(N) setup.
- **Linear along grid lines**: if you move exactly along a row or column, the result is exactly linear.

### Python Implementation

```python
import numpy as np

def bilinear_interpolate(grid, x, y):
    """
    Bilinear interpolation on a regular 2D grid.

    Parameters
    ----------
    grid : np.ndarray, shape (nrows, ncols)
        Known values on the regular grid.
        grid[row, col] corresponds to y=row, x=col.
    x : float or np.ndarray
        Query column positions (can be fractional).
    y : float or np.ndarray
        Query row positions (can be fractional).

    Returns
    -------
    np.ndarray
        Interpolated values at (x, y).
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)

    # Integer part = grid cell index
    x0 = np.floor(x).astype(int)
    y0 = np.floor(y).astype(int)
    x1 = x0 + 1
    y1 = y0 + 1

    # Clip to grid bounds
    x0 = np.clip(x0, 0, grid.shape[1] - 1)
    x1 = np.clip(x1, 0, grid.shape[1] - 1)
    y0 = np.clip(y0, 0, grid.shape[0] - 1)
    y1 = np.clip(y1, 0, grid.shape[0] - 1)

    # Fractional part = interpolation weights
    tx = x - x0
    ty = y - y0

    # Four corner values
    Q11 = grid[y0, x0]
    Q21 = grid[y0, x1]
    Q12 = grid[y1, x0]
    Q22 = grid[y1, x1]

    # Bilinear formula
    return (1 - tx) * (1 - ty) * Q11 \
         +      tx  * (1 - ty) * Q21 \
         + (1 - tx) *      ty  * Q12 \
         +      tx  *      ty  * Q22


# --- Example ---
# Known 4x4 grid of values
grid = np.array([
    [0.0, 1.0, 2.0, 3.0],
    [1.0, 2.0, 3.0, 4.0],
    [2.0, 3.0, 4.0, 5.0],
    [3.0, 4.0, 5.0, 6.0],
], dtype=float)

# Query at fractional positions
print(bilinear_interpolate(grid, x=1.5, y=1.5))   # → 3.0 (centre of cell)
print(bilinear_interpolate(grid, x=0.0, y=0.0))   # → 0.0 (exact grid point)
print(bilinear_interpolate(grid, x=2.3, y=0.7))   # → interpolated
```

### Using scipy

```python
from scipy.interpolate import RegularGridInterpolator
import numpy as np

rows = np.array([0, 500, 1000, 1500, 2000])   # GCP row indices
cols = np.array([0, 500, 1000, 1500])          # GCP col indices
lat_gcp = np.random.uniform(50, 55, (5, 4))   # lat at each GCP
lon_gcp = np.random.uniform(3, 8, (5, 4))     # lon at each GCP

lat_interp = RegularGridInterpolator((rows, cols), lat_gcp, method='linear')
lon_interp = RegularGridInterpolator((rows, cols), lon_gcp, method='linear')

# Query at any (row, col) — including non-GCP positions
query_points = np.array([[750, 250], [1200, 800]])  # (row, col) pairs
lats = lat_interp(query_points)
lons = lon_interp(query_points)
```

---

## 2. Spline Interpolation

Splines fix bilinear interpolation's main weakness: the kinks at cell boundaries. A **spline** is a piecewise polynomial that is constrained to be smooth at each internal node.

### 1D Cubic Spline: the Building Block

Given `n` data points `(x_i, y_i)`, a cubic spline fits a **cubic polynomial** to each interval `[x_i, x_{i+1}]`, with the constraint that the function **and its first two derivatives are continuous** at every knot `x_i`.

On each interval `i`, the polynomial is:

```
S_i(x) = a_i + b_i(x - x_i) + c_i(x - x_i)² + d_i(x - x_i)³
```

The four coefficients `(a_i, b_i, c_i, d_i)` are determined by four conditions per interval:
1. **Value match at left knot**: `S_i(x_i) = y_i`
2. **Value match at right knot**: `S_i(x_{i+1}) = y_{i+1}`
3. **C1 continuity** (first derivative matches): `S_i'(x_{i+1}) = S_{i+1}'(x_{i+1})`
4. **C2 continuity** (second derivative matches): `S_i''(x_{i+1}) = S_{i+1}''(x_{i+1})`

This gives `4(n-1)` equations for `4(n-1)` unknowns (solvable as a tridiagonal linear system).

Two additional **boundary conditions** are needed to close the system. Common choices:
- **Natural spline**: `S''(x_0) = S''(x_{n-1}) = 0` (zero curvature at endpoints)
- **Not-a-knot**: third derivative is continuous at `x_1` and `x_{n-2}` (default in scipy)
- **Clamped**: specify `S'(x_0)` and `S'(x_{n-1})` explicitly

### 2D Bivariate Spline (`RectBivariateSpline`)

For a 2D grid, the extension is the **tensor-product spline**. The idea: apply cubic splines first along all rows, then along all columns (or equivalently, fit a surface of the form):

```
S(x, y) = Σ_i Σ_j c_ij · B_i(x) · B_j(y)
```

Where `B_i(x)` and `B_j(y)` are **B-spline basis functions** — piecewise polynomials of degree `k` (usually `k=3`, cubic) that are non-zero only over a local interval.

The coefficients `c_ij` are determined by least-squares fitting to the grid data, with a smoothing parameter `s` controlling the trade-off between fidelity and smoothness.

### Properties of Cubic Spline vs Bilinear

| Property | Bilinear | Cubic Spline |
|---|---|---|
| Polynomial degree per cell | 1 (linear) | 3 (cubic) |
| Continuity | C0 (value only) | C2 (value + 1st + 2nd derivative) |
| Boundary kinks | Yes | No |
| Smoothness | Low — "blocky" look | High — smooth surface |
| Oscillation risk | None | Can overshoot (Runge phenomenon) |
| Computational cost | O(1) per query | O(k²) per query, higher setup |
| Local support | 4 neighbours | (k+1)² neighbours |

### Python Implementation: 1D Cubic Spline from Scratch

```python
import numpy as np

def natural_cubic_spline(x, y):
    """
    Compute natural cubic spline coefficients for data (x, y).
    Returns arrays (a, b, c, d) where on interval [x_i, x_{i+1}]:
      S_i(t) = a_i + b_i*(t-x_i) + c_i*(t-x_i)^2 + d_i*(t-x_i)^3
    """
    n = len(x)
    h = np.diff(x)           # interval widths h_i = x_{i+1} - x_i

    # Build tridiagonal system for second derivatives m_i = S''(x_i)
    # Natural BC: m_0 = m_{n-1} = 0
    A = np.zeros((n, n))
    rhs = np.zeros(n)

    A[0, 0] = 1.0            # natural BC: m_0 = 0
    A[-1, -1] = 1.0          # natural BC: m_{n-1} = 0

    for i in range(1, n - 1):
        A[i, i-1] = h[i-1]
        A[i, i]   = 2 * (h[i-1] + h[i])
        A[i, i+1] = h[i]
        rhs[i]    = 3 * ((y[i+1] - y[i]) / h[i] - (y[i] - y[i-1]) / h[i-1])

    m = np.linalg.solve(A, rhs)  # second derivatives at knots

    # Compute spline coefficients
    a = y[:-1]
    b = (y[1:] - y[:-1]) / h - h * (2*m[:-1] + m[1:]) / 3
    c = m[:-1]
    d = (m[1:] - m[:-1]) / (3 * h)

    return a, b, c, d, x


def spline_eval(a, b, c, d, knots, x_query):
    """Evaluate cubic spline at query points x_query."""
    x_query = np.atleast_1d(x_query)
    result = np.zeros_like(x_query, dtype=float)

    for k, xq in enumerate(x_query):
        # Find which interval xq falls in
        i = np.searchsorted(knots[1:], xq, side='right')
        i = np.clip(i, 0, len(a) - 1)
        t = xq - knots[i]
        result[k] = a[i] + b[i]*t + c[i]*t**2 + d[i]*t**3

    return result


# --- Example ---
x = np.array([0.0, 1.0, 2.0, 3.0, 4.0])
y = np.array([0.0, 1.0, 0.5, 2.0, 1.5])

a, b, c, d, knots = natural_cubic_spline(x, y)

x_fine = np.linspace(0, 4, 200)
y_spline = spline_eval(a, b, c, d, knots, x_fine)
```

### Python Implementation: 2D Bivariate Spline with scipy

```python
from scipy.interpolate import RectBivariateSpline
import numpy as np

# GCP grid: known lat values at (row_i, col_j) positions
gcp_rows = np.array([0, 500, 1000, 1500, 2000, 2500])   # 6 row positions
gcp_cols = np.array([0, 400, 800, 1200, 1600])            # 5 col positions

# lat_gcp[i, j] = latitude at (gcp_rows[i], gcp_cols[j])
lat_gcp = np.array([
    [51.00, 51.05, 51.10, 51.15, 51.20],
    [51.10, 51.15, 51.20, 51.25, 51.30],
    [51.20, 51.25, 51.30, 51.35, 51.40],
    [51.30, 51.35, 51.40, 51.45, 51.50],
    [51.40, 51.45, 51.50, 51.55, 51.60],
    [51.50, 51.55, 51.60, 51.65, 51.70],
])
lon_gcp = lat_gcp * 0 + 4.0   # simplified: constant lon for illustration

# Build spline interpolators
# kx=ky=3 → cubic spline in both directions (default)
# kx=ky=1 → bilinear (same as RegularGridInterpolator with method='linear')
lat_spline = RectBivariateSpline(gcp_rows, gcp_cols, lat_gcp, kx=3, ky=3)
lon_spline = RectBivariateSpline(gcp_rows, gcp_cols, lon_gcp, kx=3, ky=3)

# --- Query single pixel ---
row, col = 750.0, 600.0
lat = lat_spline(row, col)[0, 0]
lon = lon_spline(row, col)[0, 0]
print(f"Pixel ({row}, {col}) → lat={lat:.6f}, lon={lon:.6f}")

# --- Query full pixel grid (vectorized) ---
all_rows = np.arange(0, 2500, 1)   # every row
all_cols = np.arange(0, 1600, 1)   # every column

lat_grid = lat_spline(all_rows, all_cols)   # shape: (2500, 1600)
lon_grid = lon_spline(all_rows, all_cols)   # shape: (2500, 1600)
# lat_grid[r, c] = latitude of pixel at (row=r, col=c)
```

**Key parameter**: `kx` and `ky` control the polynomial degree:
- `kx=ky=1` → bilinear (same result as bilinear, but via spline API)
- `kx=ky=3` → bicubic (smooth, recommended for geocoding)
- `kx=ky=5` → quintic (smoother but slower, rarely needed)

---

## 3. Visual Comparison

To see the difference concretely, consider a 1D case with sparse known points:

```python
import numpy as np
import matplotlib.pyplot as plt
from scipy.interpolate import RectBivariateSpline, CubicSpline

# Sparse known data (simulates a GCP row)
x_known = np.array([0.0, 2.0, 4.0, 6.0, 8.0, 10.0])
y_known = np.array([0.0, 1.5, 1.0, 3.0, 2.5, 2.0])

x_fine = np.linspace(0, 10, 500)

# Bilinear (piecewise linear in 1D)
y_linear = np.interp(x_fine, x_known, y_known)

# Cubic spline (C2 smooth)
cs = CubicSpline(x_known, y_known)
y_cubic = cs(x_fine)

plt.figure(figsize=(10, 4))
plt.scatter(x_known, y_known, color='black', zorder=5, label='Known GCPs')
plt.plot(x_fine, y_linear, label='Bilinear (linear)', linestyle='--')
plt.plot(x_fine, y_cubic,  label='Cubic spline (C2 smooth)')
plt.legend()
plt.title('Bilinear vs Cubic Spline Interpolation')
plt.xlabel('Pixel index')
plt.ylabel('Latitude')
plt.tight_layout()
plt.show()
```

The bilinear curve has sharp corners at each GCP position. The cubic spline is smooth — it has continuous first and second derivatives everywhere.

---

## 4. Applied to SAR SLC Geocoding

```python
import xml.etree.ElementTree as ET
import numpy as np
from scipy.interpolate import RectBivariateSpline

def get_pixel_coordinates(annotation_xml: str, image_height: int, image_width: int):
    """
    Return (lat_grid, lon_grid) arrays of shape (image_height, image_width)
    by parsing the Sentinel-1 annotation XML and applying bicubic spline
    interpolation over the geolocation GCP grid.
    """
    tree = ET.parse(annotation_xml)
    root = tree.getroot()

    lines, pixels, lats, lons = [], [], [], []
    for pt in root.findall('.//geolocationGridPoint'):
        lines.append(int(pt.find('line').text))
        pixels.append(int(pt.find('pixel').text))
        lats.append(float(pt.find('latitude').text))
        lons.append(float(pt.find('longitude').text))

    lines  = np.array(lines)
    pixels = np.array(pixels)
    lats   = np.array(lats)
    lons   = np.array(lons)

    unique_lines  = np.unique(lines)
    unique_pixels = np.unique(pixels)
    n_l = len(unique_lines)
    n_p = len(unique_pixels)

    lat_gcp = lats.reshape(n_l, n_p)
    lon_gcp = lons.reshape(n_l, n_p)

    # Bicubic spline interpolators
    lat_interp = RectBivariateSpline(unique_lines, unique_pixels, lat_gcp, kx=3, ky=3)
    lon_interp = RectBivariateSpline(unique_lines, unique_pixels, lon_gcp, kx=3, ky=3)

    # Evaluate at every pixel
    all_rows = np.arange(image_height)
    all_cols = np.arange(image_width)

    lat_full = lat_interp(all_rows, all_cols)   # (image_height, image_width)
    lon_full = lon_interp(all_rows, all_cols)   # (image_height, image_width)

    return lat_full, lon_full


# Usage
lat_grid, lon_grid = get_pixel_coordinates(
    annotation_xml="annotation/s1a-iw2-slc-vv-20210501.xml",
    image_height=15000,
    image_width=25000
)

# Now: lat_grid[r, c] and lon_grid[r, c] give coordinates of pixel (r, c)
print(lat_grid.shape)   # (15000, 25000)
```

**Note on memory**: a 15000×25000 float64 array is ~3 GB. For ship detection you typically work per-burst (~1500×25000) which is ~0.3 GB per array — manageable. Or compute on demand per chip rather than the full grid.

---

## Summary

| | Bilinear | Cubic Spline |
|---|---|---|
| Formula | `(1-tx)(1-ty)Q11 + tx(1-ty)Q21 + (1-tx)ty Q12 + tx·ty Q22` | Piecewise cubic `a + b(x-xi) + c(x-xi)² + d(x-xi)³`, C2 at knots |
| Continuity | C0 — continuous value only | C2 — continuous up to 2nd derivative |
| Edge artefacts | Sharp kinks at cell boundaries | None |
| Accuracy | Lower (linear error) | Higher (cubic error) |
| Risk | None | Can oscillate if data is noisy |
| scipy class | `RegularGridInterpolator(method='linear')` | `RectBivariateSpline(kx=3, ky=3)` |
| Use for geocoding | Acceptable | Recommended |
