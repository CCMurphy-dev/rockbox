/***************************************************************************
 * Thumbnail cache for per-item album art in list/browser views.
 *
 * LRU cache of THUMB_SIZE×THUMB_SIZE thumbnails, keyed by folder path.
 * On first access for a folder, searches for cover art files and decodes
 * them at thumbnail size using read_bmp_file with FORMAT_RESIZE.
 ***************************************************************************/

#include "config.h"

#ifdef HAVE_LCD_COLOR

#include <stdio.h>
#include <string.h>
#include "applimits.h"
#include "file.h"
#include "thumb_cache.h"
#include "lcd.h"
#include "recorder/bmp.h"
#include "recorder/jpeg_load.h"
#include "system.h"
#include "kernel.h"

#define THUMB_SLOTS  8
#define THUMB_PIXELS (THUMB_SIZE * THUMB_SIZE)
/* Byte size of pixel data for one slot */
#define THUMB_DATA_SZ (THUMB_PIXELS * sizeof(fb_data))
/* Extra working space for BMP scaling + JPEG decode overhead (38KB+) */
#define THUMB_LOAD_SZ (THUMB_DATA_SZ + THUMB_SIZE * sizeof(uint32_t) * 10 + (48 * 1024))

/* Cover art filenames to try, in priority order */
static const char * const cover_names[] = {
    "cover.jpg", "cover.jpeg", "cover.bmp",
    "folder.jpg", "folder.jpeg",
    "Folder.jpg", "Cover.jpg",
    "artwork.jpg", "art.jpg",
    NULL
};

struct thumb_slot {
    char    path[MAX_PATH]; /* folder path — empty = unused */
    fb_data pixels[THUMB_PIXELS];
    bool    has_art;        /* true = successfully loaded */
    int     lru_tick;
};

static struct thumb_slot slots[THUMB_SLOTS];
static int global_tick = 0;

void thumb_cache_init(void)
{
    memset(slots, 0, sizeof(slots));
    global_tick = 0;
}

void thumb_cache_flush(void)
{
    for (int i = 0; i < THUMB_SLOTS; i++)
        slots[i].path[0] = '\0';
}

/* Find existing slot for folder, or -1 */
static int find_slot(const char *folder)
{
    for (int i = 0; i < THUMB_SLOTS; i++)
        if (slots[i].path[0] && strcmp(slots[i].path, folder) == 0)
            return i;
    return -1;
}

/* Return least-recently-used slot index */
static int evict_slot(void)
{
    int oldest = 0;
    for (int i = 1; i < THUMB_SLOTS; i++)
        if (!slots[i].path[0] || slots[i].lru_tick < slots[oldest].lru_tick)
            oldest = i;
    return oldest;
}

/* Try to load cover art from folder into out[THUMB_PIXELS].
 * Returns true if art was found and decoded. */
static bool load_art(const char *folder, fb_data *out)
{
    /* Use a static load buffer so we don't blow the stack.
     * Only one load can happen at a time (we're single-threaded here). */
    static unsigned char load_buf[THUMB_LOAD_SZ];

    char path[MAX_PATH];
    struct bitmap bm;

    for (int i = 0; cover_names[i] != NULL; i++) {
        snprintf(path, sizeof(path), "%s/%s", folder, cover_names[i]);

        bm.width  = THUMB_SIZE;
        bm.height = THUMB_SIZE;
        bm.data   = load_buf;

        /* Choose decoder based on extension */
        const char *ext = strrchr(cover_names[i], '.');
        int ret;
        if (ext && (strcasecmp(ext, ".jpg") == 0 || strcasecmp(ext, ".jpeg") == 0))
            ret = read_jpeg_file(path, &bm, sizeof(load_buf),
                                 FORMAT_NATIVE | FORMAT_RESIZE | FORMAT_KEEP_ASPECT,
                                 NULL);
        else
            ret = read_bmp_file(path, &bm, sizeof(load_buf),
                                FORMAT_NATIVE | FORMAT_RESIZE | FORMAT_KEEP_ASPECT,
                                NULL);
        if (ret > 0) {
            /* Copy decoded pixels into the slot.
             * bm.width/height may differ from THUMB_SIZE (keep-aspect),
             * so centre the result in the slot. */
            memset(out, 0, THUMB_DATA_SZ); /* black background */
            int src_w = MIN(bm.width,  THUMB_SIZE);
            int src_h = MIN(bm.height, THUMB_SIZE);
            int dst_x = (THUMB_SIZE - src_w) / 2;
            int dst_y = (THUMB_SIZE - src_h) / 2;
            fb_data *src = (fb_data *)load_buf;
            for (int row = 0; row < src_h; row++) {
                memcpy(&out[(dst_y + row) * THUMB_SIZE + dst_x],
                       &src[row * bm.width],
                       src_w * sizeof(fb_data));
            }
            return true;
        }
    }
    return false;
}

const fb_data *thumb_cache_get(const char *folder_path)
{
    if (!folder_path || !folder_path[0])
        return NULL;

    global_tick++;

    int slot = find_slot(folder_path);
    if (slot >= 0) {
        slots[slot].lru_tick = global_tick;
        return slots[slot].has_art ? slots[slot].pixels : NULL;
    }

    /* Not in cache — load it */
    slot = evict_slot();
    strlcpy(slots[slot].path, folder_path, MAX_PATH);
    slots[slot].lru_tick = global_tick;
    slots[slot].has_art  = load_art(folder_path, slots[slot].pixels);
    return slots[slot].has_art ? slots[slot].pixels : NULL;
}

#endif /* HAVE_LCD_COLOR */
