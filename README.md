## Subjective Meshy 3D AI Data Source

On-demand BrainBoost data source for the Meshy API.

### Features

- Text to 3D preview and refine
- Image to 3D and multi-image to 3D
- Retexture, remesh, rigging, and animation
- Text to image and image to image
- Retrieve, list, delete, and stream task flows
- Optional polling for completion and output downloads

### Configuration

Use `get_connection_data()` for the supported connection fields. The main required setting is `api_key`, which can also come from `MESHY_API_KEY`.

### Tests

```bash
pytest -q tests/test_meshy_datasource.py
```
