If we start with a symmetrical object, the addon saves symmetry data to JSON file. This allows us to enforce geometry no matter what later on.
Now, we can choose which axis will be used for symmetry. The Threshold defines how much a vertex can deviate before it's not recognised as part of a pair.
Toggle for Vertex Groups - is mostly for finding bugs/making sure. Toggle it, and after saving data, we get vprtex groups with left and right verts that make pairs, middle verts(if there are any) and unassigned.
Now applying - you can choose the axi and it should choose a file for this axis. It's possible to manually choose the desired file.

Now warnings - if the vertex count changes the old JSON will be obsolete. Also, to my eternal shame, it was written with the help of gpt, there may be bugs
