import React, { useState, useCallback } from 'react'
import axios from 'axios'

const API_BASE = 'http://localhost:8000'

function App() {
  const [file, setFile] = useState(null)
  const [preview, setPreview] = useState(null)
  const [svgResult, setSvgResult] = useState(null)
  const [detections, setDetections] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [dragActive, setDragActive] = useState(false)

  const handleFileChange = (e) => {
    const selected = e.target.files[0]
    if (selected) processFile(selected)
  }

  const processFile = (selected) => {
    if (!selected.type.match(/image\/(jpeg|jpg|png)/)) {
      setError('Only JPG and PNG files are supported')
      return
    }
    setFile(selected)
    setError(null)
    setSvgResult(null)
    setDetections(null)

    const reader = new FileReader()
    reader.onload = (e) => setPreview(e.target.result)
    reader.readAsDataURL(selected)
  }

  const handleDrag = useCallback((e) => {
    e.preventDefault()
    e.stopPropagation()
    if (e.type === 'dragenter' || e.type === 'dragover') {
      setDragActive(true)
    } else if (e.type === 'dragleave') {
      setDragActive(false)
    }
  }, [])

  const handleDrop = useCallback((e) => {
    e.preventDefault()
    e.stopPropagation()
    setDragActive(false)
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      processFile(e.dataTransfer.files[0])
    }
  }, [])

  const handleDigitize = async () => {
    if (!file) return
    setLoading(true)
    setError(null)

    const formData = new FormData()
    formData.append('file', file)

    try {
      const response = await axios.post(`${API_BASE}/api/digitize`, formData, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 120000  // 2 minutes (OCR can be slow)
      })

      setSvgResult(response.data.svg)
      setDetections({
        shapes: response.data.shapes.length,
        text: response.data.text_blocks.length,
        width: response.data.original_width,
        height: response.data.original_height,
        shapeDetails: response.data.shapes,
        textDetails: response.data.text_blocks
      })
    } catch (err) {
      const msg = err.response?.data?.detail || err.message || 'Unknown error'
      setError(`Digitization failed: ${msg}`)
    } finally {
      setLoading(false)
    }
  }

  const downloadSvg = () => {
    if (!svgResult) return
    const blob = new Blob([svgResult], { type: 'image/svg+xml' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `digitized_${file.name.replace(/\.[^/.]+$/, '')}.svg`
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
  }

  return (
    <div className="app">
      <header className="header">
        <h1>🔧 Engineering Drawing Digitizer</h1>
        <p>Upload a JPG/PNG drawing to convert it into an SVG with detected shapes & text</p>
      </header>

      <main className="main">
        {/* Upload Area */}
        <div
          className={`upload-zone ${dragActive ? 'active' : ''}`}
          onDragEnter={handleDrag}
          onDragLeave={handleDrag}
          onDragOver={handleDrag}
          onDrop={handleDrop}
        >
          <input
            type="file"
            id="file-input"
            accept=".jpg,.jpeg,.png"
            onChange={handleFileChange}
            className="file-input"
          />
          <label htmlFor="file-input" className="upload-label">
            <div className="upload-icon">📁</div>
            <p><strong>Click to upload</strong> or drag & drop</p>
            <p className="hint">JPG, PNG — max 20MB</p>
          </label>
        </div>

        {error && <div className="error-banner">⚠️ {error}</div>}

        {/* Preview */}
        {preview && (
          <div className="preview-section">
            <h3>Original Drawing</h3>
            <img src={preview} alt="Preview" className="preview-img" />
            <button
              onClick={handleDigitize}
              disabled={loading}
              className="btn-primary"
            >
              {loading ? '⏳ Processing...' : '🔍 Digitize Drawing'}
            </button>
          </div>
        )}

        {/* Loading */}
        {loading && (
          <div className="loading-section">
            <div className="spinner"></div>
            <p>Detecting shapes and text... This may take a moment.</p>
            <p className="sub">EasyOCR loads models on first use.</p>
          </div>
        )}

        {/* Results */}
        {svgResult && !loading && (
          <div className="results-section">
            <div className="results-header">
              <h3>✅ Digitized SVG</h3>
              <button onClick={downloadSvg} className="btn-secondary">
                ⬇️ Download SVG
              </button>
            </div>

            {detections && (
              <div className="stats">
                <div className="stat-card">
                  <span className="stat-num">{detections.shapes}</span>
                  <span className="stat-label">Shapes</span>
                </div>
                <div className="stat-card">
                  <span className="stat-num">{detections.text}</span>
                  <span className="stat-label">Text Blocks</span>
                </div>
                <div className="stat-card">
                  <span className="stat-num">{detections.width}×{detections.height}</span>
                  <span className="stat-label">Dimensions</span>
                </div>
              </div>
            )}

            <div className="svg-container">
              <div dangerouslySetInnerHTML={{ __html: svgResult }} />
            </div>

            {/* Detection Details */}
            {detections && (
              <div className="details-section">
                <h4>Detected Shapes</h4>
                <div className="details-list">
                  {detections.shapeDetails.map((s, i) => (
                    <div key={i} className="detail-item">
                      <span className="detail-type">{s.type}</span>
                      <span className="detail-info">
                        {s.type === 'line' && `(${s.x1},${s.y1}) → (${s.x2},${s.y2})`}
                        {s.type === 'rect' && `(${s.x},${s.y}) ${s.width}×${s.height}`}
                        {s.type === 'circle' && `center(${s.cx},${s.cy}) r=${s.r}`}
                      </span>
                    </div>
                  ))}
                  {detections.shapeDetails.length === 0 && (
                    <p className="empty">No shapes detected</p>
                  )}
                </div>

                <h4>Detected Text</h4>
                <div className="details-list">
                  {detections.textDetails.map((t, i) => (
                    <div key={i} className="detail-item">
                      <span className="detail-text">"{t.text}"</span>
                      <span className="detail-meta">
                        at ({t.x},{t.y}) · conf: {(t.confidence * 100).toFixed(0)}%
                      </span>
                    </div>
                  ))}
                  {detections.textDetails.length === 0 && (
                    <p className="empty">No text detected (EasyOCR may still be loading)</p>
                  )}
                </div>
              </div>
            )}
          </div>
        )}
      </main>

      <footer className="footer">
        <p>Built with React + FastAPI + OpenCV + EasyOCR</p>
      </footer>
    </div>
  )
}

export default App
