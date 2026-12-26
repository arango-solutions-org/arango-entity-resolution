# Diagrams

Mermaid sources, each with a rendered SVG of the same name.

| Diagram | Shows |
|---------|-------|
| [high-level-architecture](high-level-architecture.svg) | The pipeline, its outputs and the agent interface, in one view |
| [system-architecture](system-architecture.svg) | Every service, the MCP server and the ArangoDB models they use |
| [component-architecture](component-architecture.svg) | The same components grouped by layer |
| [architecture](architecture.svg) | A simpler overview of data flow from sources to outputs |
| [workflow](workflow.svg) | The stages of a run, with the incremental and agent paths |
| [arango-multimodel](arango-multimodel.svg) | How documents, graphs and search are used together in ArangoDB |

The diagrams for the outreach article are in [outreach/diagrams.md](../outreach/diagrams.md).

## Changing a Diagram

Edit the `.mermaid` file, then render it again and commit both. The SVG does not
update by itself.

```bash
npm install -g @mermaid-js/mermaid-cli
cd docs/diagrams
mmdc -b white -i workflow.mermaid -o workflow.svg
```

The [Mermaid Live Editor](https://mermaid.live/) previews a source without installing
anything.
