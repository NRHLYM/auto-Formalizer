"""
modules/data_structures.py

- NodeStatus (Enum)
- ConceptNode (Class)
- ConceptualGraph (Class)
"""

import uuid
import json
from enum import Enum, auto
from collections import deque


class NodeStatus(Enum):
    TO_EXPAND = auto()
    GROUNDED = auto()
    TO_SYNTHESIZE = auto()


class ConceptNode:

    def __init__(self, name: str, parent=None):
        self.id = str(uuid.uuid4())
        self.name: str = name.strip()
        self.status: NodeStatus = NodeStatus.TO_EXPAND
        self.dependencies: list['ConceptNode'] = []
        self.parent: 'ConceptNode' | None = parent

        #self.grounded_definition: str | None = None
        self.grounded_definition: list[str] = []
        self.grounding_info: dict | None = None
        # self.reference_snippet: str | None = None

    def __repr__(self):
        return f"Node(name='{self.name.strip()}', status={self.status.name})"

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "status": self.status.name,
            "parent_id": self.parent.id if self.parent else None,
            "dependency_ids": [dep.id for dep in self.dependencies],
            "grounded_definition": self.grounded_definition
        }


class ConceptualGraph:

    def __init__(self, root_name: str):
        self.root = ConceptNode(name=root_name)
        self.nodes: dict[str, ConceptNode] = {self.root.id: self.root}

        self._nodes_by_name: dict[str, ConceptNode] = {
            self.root.name.lower().strip(): self.root
        }

    def add_node(self, name: str, parent: ConceptNode) -> ConceptNode:
        new_node = ConceptNode(name=name, parent=parent)
        parent.dependencies.append(new_node)
        self.nodes[new_node.id] = new_node

        self._nodes_by_name[new_node.name.lower().strip()] = new_node

        return new_node

    def find_node_by_name(self, name: str) -> ConceptNode | None:
        return self._nodes_by_name.get(name.lower().strip())

    def get_build_order(self) -> list[ConceptNode]:
        build_order = []
        visited = set()

        def post_order_traverse(node: ConceptNode):
            if node.id in visited:
                return
            visited.add(node.id)

            for dep in node.dependencies:
                post_order_traverse(dep)

            build_order.append(node)

        post_order_traverse(self.root)
        return build_order

    def to_json(self) -> str:
        data = {
            "root_id": self.root.id,
            "nodes": [node.to_dict() for node in self.nodes.values()]
        }
        return json.dumps(data, indent=2, ensure_ascii=False)

    @staticmethod
    def from_json(json_str: str) -> 'ConceptualGraph':
        data = json.loads(json_str)

        graph = ConceptualGraph("DUMMY")
        graph.nodes.clear()
        graph._nodes_by_name.clear()

        temp_nodes = {}  # id -> ConceptNode
        node_data_map = {}  # id -> dict data

        for n_data in data["nodes"]:
            nid = n_data["id"]
            name = n_data["name"]

            new_node = ConceptNode(name=name)
            new_node.id = nid

            if "status" in n_data:
                new_node.status = getattr(NodeStatus, n_data["status"])

            new_node.grounded_definition = n_data.get("grounded_definition", [])

            temp_nodes[nid] = new_node
            node_data_map[nid] = n_data

            graph.nodes[nid] = new_node
            graph._nodes_by_name[name.lower().strip()] = new_node

        for nid, node in temp_nodes.items():
            n_data = node_data_map[nid]

            parent_id = n_data.get("parent_id")
            if parent_id and parent_id in temp_nodes:
                node.parent = temp_nodes[parent_id]

            dep_ids = n_data.get("dependency_ids", [])
            for dep_id in dep_ids:
                if dep_id in temp_nodes:
                    node.dependencies.append(temp_nodes[dep_id])

        root_id = data.get("root_id")
        if root_id and root_id in temp_nodes:
            graph.root = temp_nodes[root_id]
        else:
            raise ValueError("Invalid Graph JSON: Root ID not found.")

        return graph