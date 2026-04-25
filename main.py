# main.py
import os
import io
import re
import requests
import yt_dlp
from flask import Flask, render_template, request, jsonify, send_file, abort, url_for
from urllib.parse import urlparse, unquote

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'jjdownloader-secret-key-change-in-production')

# Configure yt-dlp options
YDL_OPTS = {
    'quiet': True,
    'no_warnings': True,
    'extract_flat': False,
    'force_generic_extractor': False,
    'ignoreerrors': True,
    'no_color': True,
    'geo_bypass': True,
}

def extract_video_info(url):
    """Extract video title, thumbnail, and direct video URL using yt-dlp"""
    try:
        with yt_dlp.YoutubeDL(YDL_OPTS) as ydl:
            info = ydl.extract_info(url, download=False)
            
            if info is None:
                return None, "Could not extract video information"
            
            # Handle playlists or multiple entries
            if 'entries' in info and info['entries']:
                info = info['entries'][0]
                if info is None:
                    return None, "No valid video found in playlist"
            
            title = info.get('title', 'Video')
            thumbnail = info.get('thumbnail', '')
            
            # Get the best video URL (prefer mp4 with both audio and video)
            video_url = None
            formats = info.get('formats', [])
            
            # Prioritize mp4 with audio
            for f in formats:
                if f.get('ext') == 'mp4' and f.get('vcodec') != 'none' and f.get('acodec') != 'none':
                    video_url = f.get('url')
                    break
            
            # If no combined mp4, get best video only format (will be merged by yt-dlp but we need URL)
            if not video_url:
                for f in formats:
                    if f.get('ext') == 'mp4' and f.get('vcodec') != 'none':
                        video_url = f.get('url')
                        break
            
            # Fallback to any direct URL
            if not video_url:
                video_url = info.get('url')
            
            if not video_url:
                return None, "Could not find a downloadable video URL"
            
            return {
                'title': title,
                'thumbnail': thumbnail,
                'video_url': video_url,
                'filename': sanitize_filename(title) + '.mp4'
            }, None
            
    except yt_dlp.utils.DownloadError as e:
        error_msg = str(e)
        if "Unsupported URL" in error_msg:
            return None, "Unsupported platform or invalid link"
        elif "Private video" in error_msg:
            return None, "This video is private"
        elif "Video unavailable" in error_msg:
            return None, "Video is unavailable"
        else:
            return None, f"Download error: {error_msg[:100]}"
    except Exception as e:
        return None, f"Unexpected error: {str(e)[:100]}"

def sanitize_filename(filename):
    """Remove invalid characters from filename"""
    # Remove invalid filename characters
    filename = re.sub(r'[<>:"/\\|?*]', '', filename)
    # Limit length
    if len(filename) > 100:
        filename = filename[:97] + '...'
    return filename.strip()

def is_supported_platform(url):
    """Check if URL is from a supported platform"""
    supported_patterns = [
        r'(?:www\.)?tiktok\.com',
        r'(?:www\.)?instagram\.com',
        r'(?:www\.)?youtube\.com',
        r'(?:www\.)?youtu\.be',
        r'(?:www\.)?facebook\.com',
        r'(?:www\.)?fb\.com',
    ]
    for pattern in supported_patterns:
        if re.search(pattern, url, re.IGNORECASE):
            return True
    return False

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/extract', methods=['POST'])
def extract():
    """Extract video info from URL"""
    data = request.get_json()
    url = data.get('url', '').strip()
    
    if not url:
        return jsonify({'error': 'Please enter a URL'}), 400
    
    if not is_supported_platform(url):
        return jsonify({'error': 'Unsupported platform. Please use TikTok, Instagram, YouTube, or Facebook links.'}), 400
    
    video_info, error = extract_video_info(url)
    
    if error:
        return jsonify({'error': error}), 400
    
    return jsonify({
        'success': True,
        'title': video_info['title'],
        'thumbnail': video_info['thumbnail'],
        'video_url': video_info['video_url'],
        'filename': video_info['filename'],
        'download_url': url_for('proxy_download', external=True, video_url=video_info['video_url'], filename=video_info['filename'])
    })

@app.route('/proxy_download')
def proxy_download():
    """Proxy download route - fetches video and serves as attachment"""
    video_url = request.args.get('video_url', '')
    filename = request.args.get('filename', 'video.mp4')
    
    if not video_url:
        abort(400, description="Missing video URL")
    
    # Sanitize filename
    filename = sanitize_filename(filename)
    if not filename.endswith('.mp4'):
        filename += '.mp4'
    
    try:
        # Stream the video from source
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        }
        
        # For Instagram/TikTok, we may need additional headers
        if 'instagram.com' in video_url or 'tiktok.com' in video_url:
            headers['Accept'] = 'video/webm,video/mp4,video/*;q=0.9,*/*;q=0.8'
            headers['Accept-Language'] = 'en-US,en;q=0.9'
        
        response = requests.get(video_url, headers=headers, stream=True, timeout=30)
        response.raise_for_status()
        
        # Get content length if available
        content_length = response.headers.get('content-length')
        
        # Create a BytesIO buffer to store the video
        video_buffer = io.BytesIO()
        
        # Download chunks to buffer
        downloaded = 0
        for chunk in response.iter_content(chunk_size=8192):
            if chunk:
                video_buffer.write(chunk)
                downloaded += len(chunk)
        
        # Seek to beginning of buffer
        video_buffer.seek(0)
        
        # Send file as attachment
        return send_file(
            video_buffer,
            as_attachment=True,
            download_name=filename,
            mimetype='video/mp4'
        )
        
    except requests.exceptions.RequestException as e:
        abort(500, description=f"Failed to fetch video: {str(e)[:100]}")
    except Exception as e:
        abort(500, description=f"Download error: {str(e)[:100]}")

# Error handlers
@app.errorhandler(400)
def bad_request(e):
    return jsonify({'error': str(e.description)}), 400

@app.errorhandler(500)
def internal_error(e):
    return jsonify({'error': str(e.description)}), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)), debug=False)
