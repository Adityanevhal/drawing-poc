"""
Engineering Drawing Digitization API
FastAPI backend for detecting shapes and text in engineering drawings.
"""

import io
import base64
import tempfile
import os
from typing import List, Dict, Any
from pathlib import Path

import cv2
import numpy as np
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import svgwrite

# EasyOCR is heavy to import, so we do it lazily or handle import errors gracefully
try:
    import easyocr
    EASYOCR_AVAILABLE = True
except ImportError:
    EASYOCR_AVAILABLE = False
    print("WARNING: EasyOCR not installed. Text detection will be disabled.")

app = FastAPI(
    title="Drawing Digitizer API",
    description="Convert engineering drawings (JPG/PNG) to SVG with detected shapes and text",
    version="1.0.0"
)

# CORS - allow React frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global EasyOCR reader (initialized on first use to avoid slow startup)
_reader = None

def get_ocr_reader():
    global _reader
    if _reader is None and EASYOCR_AVAILABLE:
        print("Initializing EasyOCR (this may take a moment)...")
        _reader = easyocr.Reader(['en'], gpu=False)
    return _reader


class DetectionResult(BaseModel):
    shapes: List[Dict[str, Any]]
    text_blocks: List[Dict[str, Any]]
    svg: str
    original_width: int
    original_height: int


# ───────────────────────────────────────────────
# Shape Detection Helpers
# ───────────────────────────────────────────────

def detect_lines(gray_img: np.ndarray, color_img: np.ndarray) -> List[Dict]:
    """Detect straight lines using Hough Transform."""
    lines = []
    # Edge detection
    edges = cv2.Canny(gray_img, 50, 150, apertureSize=3)
    # Hough Lines
    hough_lines = cv2.HoughLinesP(
        edges, 
        rho=1, 
        theta=np.pi/180, 
        threshold=50,
        minLineLength=30, 
        maxLineGap=10
    )

    if hough_lines is not None:
        for line in hough_lines[:50]:  # Limit to avoid clutter
            x1, y1, x2, y2 = line[0]
            lines.append({
                "type": "line",
                "x1": int(x1), "y1": int(y1),
                "x2": int(x2), "y2": int(y2),
                "stroke": "#2c3e50",
                "stroke_width": 2
            })
    return lines


def detect_rectangles(gray_img: np.ndarray) -> List[Dict]:
    """Detect rectangles and squares using contour approximation."""
    rects = []
    # Threshold to binary
    _, thresh = cv2.threshold(gray_img, 150, 255, cv2.THRESH_BINARY_INV)

    # Morphological closing to connect broken lines
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    thresh = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel, iterations=1)

    contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    for cnt in contours:
        epsilon = 0.04 * cv2.arcLength(cnt, True)
        approx = cv2.approxPolyDP(cnt, epsilon, True)

        # Rectangle has 4 vertices
        if len(approx) == 4:
            x, y, w, h = cv2.boundingRect(approx)
            aspect_ratio = float(w) / h if h > 0 else 0

            # Filter out very small detections
            if w > 20 and h > 20:
                # Check if it's actually a rectangle (not too skewed)
                area = cv2.contourArea(cnt)
                bounding_area = w * h
                if area > 0 and bounding_area > 0 and (area / bounding_area) > 0.5:
                    rects.append({
                        "type": "rect",
                        "x": int(x),
                        "y": int(y),
                        "width": int(w),
                        "height": int(h),
                        "fill": "none",
                        "stroke": "#3498db",
                        "stroke_width": 2,
                        "rx": 0  # sharp corners
                    })
    return rects


# def detect_circles(gray_img: np.ndarray) -> List[Dict]:
#     """Detect circles using Hough Circle Transform."""
#     circles_list = []
#     # Hough Circles
#     circles = cv2.HoughCircles(
#         gray_img,
#         cv2.HOUGH_GRADIENT,
#         dp=1.2,
#         minDist=30,
#         param1=100,
#         param2=30,
#         minRadius=10,
#         maxRadius=200
#     )

    # if circles is not None:
    #     circles = np.uint16(np.around(circles))
    #     for c in circles[0, :]:
    #         x, y, r = int(c[0]), int(c[1]), int(c[2])
    #         circles_list.append({
    #             "type": "circle",
    #             "cx": x,
    #             "cy": y,
    #             "r": r,
    #             "fill": "none",
    #             "stroke": "#ffffff",
    #             "stroke_width": 2
    #         })
    # return circles_list


def detect_text_easyocr(color_img: np.ndarray) -> List[Dict]:
    """Extract text using EasyOCR."""
    if not EASYOCR_AVAILABLE:
        return []

    reader = get_ocr_reader()
    if reader is None:
        return []

    results = reader.readtext(color_img, detail=1)
    text_blocks = []

    for (bbox, text, conf) in results:
        if conf < 0.3:  # Filter low confidence
            continue

        # bbox is list of 4 points: top-left, top-right, bottom-right, bottom-left
        pts = np.array(bbox, dtype=np.int32)
        x, y, w, h = cv2.boundingRect(pts)

        text_blocks.append({
            "type": "text",
            "x": int(x),
            "y": int(y + h),  # SVG text baseline is at y
            "text": text.strip(),
            "font_size": max(10, int(h * 0.8)),
            "fill": "#2c3e50",
            "confidence": float(conf),
            "width": int(w),
            "height": int(h)
        })

    return text_blocks


# ───────────────────────────────────────────────
# SVG Generation
# ───────────────────────────────────────────────

def generate_svg(shapes: List[Dict], text_blocks: List[Dict], width: int, height: int) -> str:
    """Generate SVG string from detected shapes and text."""
    dwg = svgwrite.Drawing(size=(width, height))

    # White background
    dwg.add(dwg.rect(insert=(0, 0), size=(width, height), fill="white"))

    # Add a subtle grid pattern for engineering feel
    grid_group = dwg.g(id="grid", stroke="#ecf0f1", stroke_width=1)
    grid_spacing = 50
    for x in range(0, width, grid_spacing):
        grid_group.add(dwg.line(start=(x, 0), end=(x, height)))
    for y in range(0, height, grid_spacing):
        grid_group.add(dwg.line(start=(0, y), end=(width, y)))
    dwg.add(grid_group)

    # Shapes group
    shapes_group = dwg.g(id="shapes")
    for shape in shapes:
        if shape["type"] == "line":
            shapes_group.add(dwg.line(
                start=(shape["x1"], shape["y1"]),
                end=(shape["x2"], shape["y2"]),
                stroke=shape["stroke"],
                stroke_width=shape["stroke_width"]
            ))
        elif shape["type"] == "rect":
            shapes_group.add(dwg.rect(
                insert=(shape["x"], shape["y"]),
                size=(shape["width"], shape["height"]),
                fill=shape["fill"],
                stroke=shape["stroke"],
                stroke_width=shape["stroke_width"],
                rx=shape.get("rx", 0)
            ))
        elif shape["type"] == "circle":
            shapes_group.add(dwg.circle(
                center=(shape["cx"], shape["cy"]),
                r=shape["r"],
                fill=shape["fill"],
                stroke=shape["stroke"],
                stroke_width=shape["stroke_width"]
            ))
    dwg.add(shapes_group)

    # Text group
    text_group = dwg.g(id="text")
    for tb in text_blocks:
        text_group.add(dwg.text(
            tb["text"],
            insert=(tb["x"], tb["y"]),
            font_size=tb["font_size"],
            fill=tb["fill"],
            font_family="Arial, sans-serif",
            font_weight="bold"
        ))
    dwg.add(text_group)

    return dwg.tostring()


# ───────────────────────────────────────────────
# API Endpoints
# ───────────────────────────────────────────────

@app.post("/api/digitize", response_model=DetectionResult)
async def digitize_drawing(file: UploadFile = File(...)):
    """
    Upload a JPG/PNG engineering drawing and receive an SVG with detected shapes and text.
    """
    # Validate file type
    allowed_types = {"image/jpeg", "image/jpg", "image/png"}
    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=400, 
            detail=f"Invalid file type: {file.content_type}. Only JPG and PNG are supported."
        )

    # Read image bytes
    contents = await file.read()
    if len(contents) > 20 * 1024 * 1024:  # 20MB limit
        raise HTTPException(status_code=400, detail="File too large. Max 20MB.")

    # Convert to OpenCV image
    nparr = np.frombuffer(contents, np.uint8)
    color_img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

    if color_img is None:
        raise HTTPException(status_code=400, detail="Could not decode image. Ensure it's a valid JPG/PNG.")

    height, width = color_img.shape[:2]
    gray_img = cv2.cvtColor(color_img, cv2.COLOR_BGR2GRAY)

    # ── Detection Pipeline ──
    lines = detect_lines(gray_img, color_img)
    rectangles = detect_rectangles(gray_img)
    # circles = detect_circles(gray_img)
    text_blocks = detect_text_easyocr(color_img)

    # Combine all shapes
    all_shapes = lines + rectangles #+ circles

    # Generate SVG
    svg_string = generate_svg(all_shapes, text_blocks, width, height)

    return DetectionResult(
        shapes=all_shapes,
        text_blocks=text_blocks,
        svg=svg_string,
        original_width=width,
        original_height=height
    )


@app.get("/api/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "ok",
        "easyocr_available": EASYOCR_AVAILABLE,
        "opencv_version": cv2.__version__
    }


@app.get("/")
async def root():
    return {"message": "Drawing Digitizer API. POST /api/digitize with a JPG/PNG file."}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
