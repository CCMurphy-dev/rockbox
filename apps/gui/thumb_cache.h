/***************************************************************************
 * Thumbnail cache for per-item album art in list/browser views.
 *
 * Provides a small LRU cache of THUMB_SIZE×THUMB_SIZE pixel thumbnails
 * keyed by folder path. Used by the list renderer to show album art
 * next to each item in the file browser.
 ***************************************************************************/

#ifndef _THUMB_CACHE_H_
#define _THUMB_CACHE_H_

#include "config.h"

#ifdef HAVE_LCD_COLOR

#include "lcd.h"

/* Thumbnail dimensions (pixels, square) */
#define THUMB_SIZE 40

/* Initialise the cache — call once at startup */
void thumb_cache_init(void);

/* Invalidate all cached entries (call when directory changes) */
void thumb_cache_flush(void);

/* Look up the thumbnail for the given folder path.
 * Loads and decodes art on first access (synchronous).
 * Returns a pointer to THUMB_SIZE×THUMB_SIZE fb_data pixels, or NULL if
 * no cover art was found in that folder. */
const fb_data *thumb_cache_get(const char *folder_path);

#endif /* HAVE_LCD_COLOR */
#endif /* _THUMB_CACHE_H_ */
