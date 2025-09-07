bl_info = {
    "name": "Enforce Symmetry Tool",
    "author": "xXWWhiteXx",
    "version": (1, 0),
    "blender": (3, 0, 0),
    "location": "View3D > Sidebar > Symmetry Tool",
    "category": "Mesh",
    "description": "Save pairs and enforce mesh symmetry",
}

import bpy
from . import symmetry_tool   # import the main script


def register():
    symmetry_tool.register()


def unregister():
    symmetry_tool.unregister()


if __name__ == "__main__":
    register()
