"""Hermes tools proxy to the dashboard's single scheduler."""
import json
from urllib.request import Request, urlopen
from mcp.server.fastmcp import FastMCP

mcp = FastMCP('cuphoton')

@mcp.tool()
def list_runs() -> list:
    """Read saved runs. metrics.residual_fraction is peak dipole residual / stamp peak (multiply by 100 for percent). centers_error_px is coordinate error in pixels, never percent. static_rms is image-unit RMS."""
    with urlopen('http://127.0.0.1:8765/api/runs', timeout=10) as r:
        return json.load(r)

@mcp.tool()
def run_pipeline(kernel_sigma: float = 1.6, dataset_id: str = "synthetic-demo-001") -> dict:
    """Run a registered pair: synthetic-demo-001 uses the GPU notebook (sigma 1.6 trial, 0.65 planted match); real-demo-001 uses CPU PNG exploration (sigma 0 recommended, working pixels). PNG outputs are display units, not calibrated measurements; inspect warnings and skipped fits. real-demo-003 runs the cuPhoton comparison on PNG-derived FITS with placeholder WCS; alignment is unverified, no synthetic truth. Poll list_runs; never invent results."""
    req = Request('http://127.0.0.1:8765/api/run', data=json.dumps({'sigma': kernel_sigma, 'dataset_id': dataset_id}).encode(), headers={'Content-Type': 'application/json'})
    with urlopen(req, timeout=10) as r:
        return json.load(r)

from imaging_tools import register
register(mcp)
from comparison_tools import register as register_comparison
register_comparison(mcp)

from summary_tools import register as register_summary
register_summary(mcp)

if __name__ == '__main__':
    mcp.run()
