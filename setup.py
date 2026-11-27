from setuptools import find_packages, setup

setup(
    name="freeathome-mcp",
    version="0.1.0",
    description="MCP server and CLI for Busch-Jaeger/ABB free@home (SysAP local REST API)",
    packages=find_packages(include=["freeathome_mcp", "freeathome_mcp.*"]),
    package_data={"freeathome_mcp": ["skills/*.md"]},
    install_requires=["click>=8.0", "mcp>=1.2,<2", "websockets>=13"],
    extras_require={"dev": ["pytest>=7"]},
    entry_points={"console_scripts": [
        "freeathome=freeathome_mcp.cli:main",
        "freeathome-mcp=freeathome_mcp.mcp_server:main",
    ]},
    python_requires=">=3.10",
)
