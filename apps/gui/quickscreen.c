/***************************************************************************
 *             __________               __   ___.
 *   Open      \______   \ ____   ____ |  | _\_ |__   _______  ___
 *   Source     |       _//  _ \_/ ___\|  |/ /| __ \ /  _ \  \/  /
 *   Jukebox    |    |   (  <_> )  \___|    < | \_\ (  <_> > <  <
 *   Firmware   |____|_  /\____/ \___  >__|_ \|___  /\____/__/\_ \
 *                     \/            \/     \/    \/            \/
 *
 * Copyright (C) 2008 by Jonathan Gordon
 *
 * This program is free software; you can redistribute it and/or
 * modify it under the terms of the GNU General Public License
 * as published by the Free Software Foundation; either version 2
 * of the License, or (at your option) any later version.
 *
 * This software is distributed on an "AS IS" basis, WITHOUT WARRANTY OF ANY
 * KIND, either express or implied.
 *
 ****************************************************************************/

#include <stdio.h>
#include "config.h"
#include "system.h"
#include "icons.h"
#include "font.h"
#include "kernel.h"
#include "misc.h"
#include "sound.h"
#include "action.h"
#include "settings_list.h"
#include "lang.h"
#include "playlist.h"
#include "viewport.h"
#include "audio.h"
#include "quickscreen.h"
#include "talk.h"
#include "list.h"
#include "option_select.h"
#include "debug.h"
#include "shortcuts.h"
#include "appevents.h"
#include "statusbar-skinned.h"
#include "skin_engine/wps_internals.h"
#include "tree.h"

 /* 1 top, 1 bottom, 2 on either side, 1 for the icons
  * if enough space, top and bottom have 2 lines */
#define MIN_LINES 5
#define MAX_NEEDED_LINES 10
 /* pixels between the 2 center items minimum or between text and icons,
  * and between text and parent boundaries */
#define MARGIN 10
#define CENTER_ICONAREA_SIZE (MARGIN+8*2)

struct quickscreen
{
    const struct settings_list *items[QUICKSCREEN_ITEM_COUNT];
    struct viewport parent[NB_SCREENS];
    struct viewport vps[NB_SCREENS][QUICKSCREEN_ITEM_COUNT];
    struct viewport vp_icons[NB_SCREENS];
    /* WPS-style overlay — positions and fonts match classicpod_dark.wps exactly */
    struct viewport vp_status[NB_SCREENS];   /* "Now Playing/Paused" — x=6, y=4       */
    struct viewport vp_title[NB_SCREENS];    /* track title (bold)   — x=4,  y=194     */
    struct viewport vp_artist[NB_SCREENS];   /* artist               — x=4,  y=215     */
    struct viewport vp_divider[NB_SCREENS];  /* "|" separator        — x=148, y=215    */
    struct viewport vp_album[NB_SCREENS];    /* album                — x=172, y=215    */
    int button_enter;
    enum quickscreen_return result;
};

/* Resolve the LCD font ID for a given WPS skin font slot (e.g. slot 5 = Bold 18px).
 * Iterates the WPS viewport tree to find the first viewport using that slot and
 * returns its resolved vp.font. WPS data stays in memory even when WPS is inactive.
 * Falls back to FONT_UI if not found. */
static int qs_get_wps_font(enum screen_type screen, int slot)
{
    struct gui_wps *gwps = skin_get_gwps(WPS, screen);
    if (!gwps || !gwps->data) return FONT_UI;
    char *buf = get_skin_buffer(gwps->data);
    if (!buf) return FONT_UI;
    struct skin_element *el;
    for (el = SKINOFFSETTOPTR(buf, gwps->data->tree);
         el; el = SKINOFFSETTOPTR(buf, el->next))
    {
        struct skin_viewport *svp = SKINOFFSETTOPTR(buf, el->data);
        if (svp && svp->parsed_fontid == slot)
            return svp->vp.font;
    }
    return FONT_UI;
}

static void quickscreen_fix_viewports(struct quickscreen *qs, enum screen_type screen)
{
    int char_height, width, pad = 0;
    int left_width = 0, right_width = 0, vert_lines;
    unsigned char *s;
    struct screen *display = &screens[screen];
    struct viewport *parent = &qs->parent[screen];
    struct viewport *vps = qs->vps[screen];
    struct viewport *vp_icons = &qs->vp_icons[screen];
    int nb_lines = viewport_get_nb_lines(parent);

    /* nb_lines only returns the number of fully visible lines, small screens
        or really large fonts could cause problems with the calculation below.
     */
    if (nb_lines == 0)
        nb_lines++;

    char_height = parent->height/nb_lines;

    /* center the icons VP first */
    *vp_icons = *parent;
    vp_icons->width = CENTER_ICONAREA_SIZE; /* abosulte smallest allowed */
    vp_icons->x = parent->x;
    vp_icons->x += (parent->width-CENTER_ICONAREA_SIZE)/2;

    vps[QUICKSCREEN_BOTTOM] = *parent;
    vps[QUICKSCREEN_TOP] = *parent;
    /* depending on the space the top/buttom items use 1 or 2 lines */
    if (nb_lines < MIN_LINES)
        vert_lines = 1;
    else
        vert_lines = 2;
    vps[QUICKSCREEN_TOP].y = parent->y;
    vps[QUICKSCREEN_TOP].height = vps[QUICKSCREEN_BOTTOM].height
            = vert_lines*char_height;
    vps[QUICKSCREEN_BOTTOM].y
            = parent->y + parent->height - vps[QUICKSCREEN_BOTTOM].height;

    /* enough space vertically, so put a nice margin */
    if (nb_lines >= MAX_NEEDED_LINES)
    {
        vps[QUICKSCREEN_TOP].y += MARGIN;
        vps[QUICKSCREEN_BOTTOM].y -= MARGIN;
    }

    vp_icons->y = vps[QUICKSCREEN_TOP].y
            + vps[QUICKSCREEN_TOP].height;
    vp_icons->height = vps[QUICKSCREEN_BOTTOM].y - vp_icons->y;

    /* adjust the left/right items widths to fit the screen nicely */
    if (qs->items[QUICKSCREEN_LEFT])
    {
        s = P2STR(ID2P(qs->items[QUICKSCREEN_LEFT]->lang_id));
        left_width = display->getstringsize(s, NULL, NULL);
    }
    if (qs->items[QUICKSCREEN_RIGHT])
    {
        s = P2STR(ID2P(qs->items[QUICKSCREEN_RIGHT]->lang_id));
        right_width = display->getstringsize(s, NULL, NULL);
    }

    width = MAX(left_width, right_width);
    if (width*2 + vp_icons->width > parent->width)
    {   /* crop text viewports */
        width = (parent->width - vp_icons->width)/2;
    }
    else
    {   /* add more gap in icons vp */
        int excess = parent->width - vp_icons->width - width*2;
        if (excess > MARGIN*4)
        {
            pad = MARGIN;
            excess -= MARGIN*2;
        }
        vp_icons->x -= excess/2;
        vp_icons->width += excess;
    }

    vps[QUICKSCREEN_LEFT] = *parent;
    vps[QUICKSCREEN_LEFT].x = parent->x + pad;
    vps[QUICKSCREEN_LEFT].width = width;

    vps[QUICKSCREEN_RIGHT] = *parent;
    vps[QUICKSCREEN_RIGHT].x = parent->x + parent->width - width - pad;
    vps[QUICKSCREEN_RIGHT].width = width;

    vps[QUICKSCREEN_LEFT].height = vps[QUICKSCREEN_RIGHT].height
            = 2*char_height;

    vps[QUICKSCREEN_LEFT].y = vps[QUICKSCREEN_RIGHT].y
            = parent->y + (parent->height/2) - char_height;

    /* shrink the icons vp by a few pixels if there is room so the arrows
       aren't drawn right next to the text */
    if (vp_icons->width > CENTER_ICONAREA_SIZE*2)
    {
        vp_icons->width -= CENTER_ICONAREA_SIZE*2/3;
        vp_icons->x += CENTER_ICONAREA_SIZE*2/6;
    }
    if (vp_icons->height > CENTER_ICONAREA_SIZE*2)
    {
        vp_icons->height -= CENTER_ICONAREA_SIZE*2/3;
        vp_icons->y += CENTER_ICONAREA_SIZE*2/6;
    }

    /* text alignment */
    vps[QUICKSCREEN_LEFT].flags &= ~VP_FLAG_ALIGNMENT_MASK; /* left-aligned */
    vps[QUICKSCREEN_TOP].flags    |= VP_FLAG_ALIGN_CENTER;  /* centered */
    vps[QUICKSCREEN_BOTTOM].flags |= VP_FLAG_ALIGN_CENTER;  /* centered */
    vps[QUICKSCREEN_RIGHT].flags  &= ~VP_FLAG_ALIGNMENT_MASK;/* right aligned*/
    vps[QUICKSCREEN_RIGHT].flags  |= VP_FLAG_ALIGN_RIGHT;

    /* WPS-style overlay viewports — exact pixel positions from classicpod_dark.wps.
     * Font slot 4 = 18px Regular, slot 5 = 18px Bold (WPS skin font table). */
    int reg_font  = qs_get_wps_font(screen, 4);
    int bold_font = qs_get_wps_font(screen, 5);

    /* "Now Playing/Paused" — matches WPS sL viewport (x=6, y=4, w=288, h=20, font Regular) */
    qs->vp_status[screen] = *parent;
    qs->vp_status[screen].x      = 6;
    qs->vp_status[screen].y      = 4;
    qs->vp_status[screen].width  = 288;
    qs->vp_status[screen].height = 20;
    qs->vp_status[screen].font   = reg_font;
    qs->vp_status[screen].flags &= ~VP_FLAG_ALIGNMENT_MASK; /* left-aligned */

    /* Track title — matches WPS 'ti' viewport (x=4, y=194, w=312, h=18, Bold, centered) */
    qs->vp_title[screen] = *parent;
    qs->vp_title[screen].x      = 4;
    qs->vp_title[screen].y      = 194;
    qs->vp_title[screen].width  = 312;
    qs->vp_title[screen].height = 18;
    qs->vp_title[screen].font   = bold_font;
    qs->vp_title[screen].flags &= ~VP_FLAG_ALIGNMENT_MASK;
    qs->vp_title[screen].flags |= VP_FLAG_ALIGN_CENTER;

    /* Artist — matches WPS 'ar' viewport (x=4, y=215, w=144, h=18, Regular, centered) */
    qs->vp_artist[screen] = *parent;
    qs->vp_artist[screen].x      = 4;
    qs->vp_artist[screen].y      = 215;
    qs->vp_artist[screen].width  = 144;
    qs->vp_artist[screen].height = 18;
    qs->vp_artist[screen].font   = reg_font;
    qs->vp_artist[screen].flags &= ~VP_FLAG_ALIGNMENT_MASK;
    qs->vp_artist[screen].flags |= VP_FLAG_ALIGN_CENTER;

    /* "|" divider — matches WPS 'dv' viewport (x=148, y=215, w=24, h=18, centered) */
    qs->vp_divider[screen] = *parent;
    qs->vp_divider[screen].x      = 148;
    qs->vp_divider[screen].y      = 215;
    qs->vp_divider[screen].width  = 24;
    qs->vp_divider[screen].height = 18;
    qs->vp_divider[screen].font   = reg_font;
    qs->vp_divider[screen].flags &= ~VP_FLAG_ALIGNMENT_MASK;
    qs->vp_divider[screen].flags |= VP_FLAG_ALIGN_CENTER;

    /* Album — matches WPS 'al' viewport (x=172, y=215, w=144, h=18, Regular, centered) */
    qs->vp_album[screen] = *parent;
    qs->vp_album[screen].x      = 172;
    qs->vp_album[screen].y      = 215;
    qs->vp_album[screen].width  = 144;
    qs->vp_album[screen].height = 18;
    qs->vp_album[screen].font   = reg_font;
    qs->vp_album[screen].flags &= ~VP_FLAG_ALIGNMENT_MASK;
    qs->vp_album[screen].flags |= VP_FLAG_ALIGN_CENTER;
}

static void quickscreen_draw(struct quickscreen *qs, enum screen_type screen)
{
    int temp, i;
    char buf[MAX_PATH];
    unsigned const char *title, *value;
    struct screen *display = &screens[screen];
    struct viewport *parent = &qs->parent[screen];
    struct viewport *vps = qs->vps[screen];
    struct viewport *vp_icons = &qs->vp_icons[screen];
    struct viewport *last_vp = display->set_viewport(parent);
#ifdef HAVE_BACKDROP_IMAGE
    /* Show the cover backdrop (loaded by quickscreen_run) behind the QS widgets. */
    skin_backdrop_show(sb_get_backdrop(screen));
    display->clear_display();
#else
    display->clear_viewport();
#endif

    for (i = 0; i < QUICKSCREEN_ITEM_COUNT; i++)
    {
        struct viewport *vp = &vps[i];
        if (!qs->items[i])
            continue;
        display->set_viewport(vp);
        vp->drawmode = DRMODE_FG; /* text only — no background fill over backdrop */

        title = P2STR(ID2P(qs->items[i]->lang_id));
        temp = option_value_as_int(qs->items[i]);
        value = option_get_valuestring(qs->items[i],
                                       buf, sizeof buf, temp);

        if (viewport_get_nb_lines(vp) < 2)
        {
            char text[MAX_PATH];
            snprintf(text, sizeof text, "%s: %s", title, value);
            display->puts(0, 0, text);
        }
        else
        {
            display->puts(0, 0, title);
            display->puts(0, 1, value);
        }
    }
    /* draw the icons */
    display->set_viewport(vp_icons);

    if (qs->items[QUICKSCREEN_TOP] != NULL)
    {
        display->mono_bitmap(bitmap_icons_7x8[Icon_UpArrow],
            (vp_icons->width/2) - 4, 0, 7, 8);
    }
    if (qs->items[QUICKSCREEN_RIGHT] != NULL)
    {
        display->mono_bitmap(bitmap_icons_7x8[Icon_FastForward],
            vp_icons->width - 8, (vp_icons->height/2) - 4, 7, 8);
    }
    if (qs->items[QUICKSCREEN_LEFT] != NULL)
    {
        display->mono_bitmap(bitmap_icons_7x8[Icon_FastBackward],
            0, (vp_icons->height/2) - 4, 7, 8);
    }
    if (qs->items[QUICKSCREEN_BOTTOM] != NULL)
    {
        display->mono_bitmap(bitmap_icons_7x8[Icon_DownArrow],
            (vp_icons->width/2) - 4, vp_icons->height - 8, 7, 8);
    }

    /* WPS-style track info overlay — exact positions and fonts matching classicpod_dark.wps */
    struct mp3entry *id3 = audio_current_track();
    if (id3)
    {
        bool paused = (audio_status() & AUDIO_STATUS_PAUSE) != 0;

        /* "Now Playing" / "Now Paused" at exact WPS sL position (x=6, y=4) */
        struct viewport *vp_s = &qs->vp_status[screen];
        vp_s->drawmode = DRMODE_FG;
        display->set_viewport(vp_s);
        display->puts(0, 0, paused ? "Paused" : "Now Playing");

        /* Track title — bold, centered, WPS 'ti' position */
        struct viewport *vp_ti = &qs->vp_title[screen];
        vp_ti->drawmode = DRMODE_FG;
        display->set_viewport(vp_ti);
        display->puts(0, 0, id3->title ? id3->title : "");

        /* Artist — centered in left block, WPS 'ar' position */
        struct viewport *vp_ar = &qs->vp_artist[screen];
        vp_ar->drawmode = DRMODE_FG;
        display->set_viewport(vp_ar);
        display->puts(0, 0, id3->artist ? id3->artist : "");

        /* "|" divider — centered, WPS 'dv' position */
        struct viewport *vp_dv = &qs->vp_divider[screen];
        vp_dv->drawmode = DRMODE_FG;
        display->set_viewport(vp_dv);
        display->puts(0, 0, "|");

        /* Album — centered in right block, WPS 'al' position */
        struct viewport *vp_al = &qs->vp_album[screen];
        vp_al->drawmode = DRMODE_FG;
        display->set_viewport(vp_al);
        display->puts(0, 0, id3->album ? id3->album : "");
    }

    skin_mark_dirty(display->screen_type);
    display->set_viewport(last_vp);
}

static void quickscreen_draw_cb(unsigned short id, void *data, void *userdata)
{
    (void)id;
    (void)data;

    FOR_NB_SCREENS(i)
        quickscreen_draw((struct quickscreen *) userdata, i);
}

static void talk_qs_option(const struct settings_list *opt, bool enqueue)
{
    if (!global_settings.talk_menu || !opt)
        return;

    if (enqueue)
        talk_id(opt->lang_id, enqueue);
    option_talk_value(opt, option_value_as_int(opt), enqueue);
}

/*
 * Does the actions associated to the given button if any
 *  - qs : the quickscreen
 *  - button : the key we are going to analyse
 * returns : true if the button corresponded to an action, false otherwise
 */
static bool quickscreen_do_button(struct quickscreen * qs, int button)
{
    int item;
    bool previous = false;
    switch(button)
    {
        case ACTION_QS_TOP:
            item = QUICKSCREEN_TOP;
            break;

        case ACTION_QS_LEFT:
            item = QUICKSCREEN_LEFT;
            previous = true;
            break;

        case ACTION_QS_DOWN:
            item = QUICKSCREEN_BOTTOM;
            previous = true;
            break;

        case ACTION_QS_RIGHT:
            item = QUICKSCREEN_RIGHT;
            break;

        default:
            return false;
    }

    if (qs->items[item] == NULL)
        return false;

    option_select_next_val(qs->items[item], previous, true);
    talk_qs_option(qs->items[item], false);
    return true;
}

#ifdef HAVE_TOUCHSCREEN
static int quickscreen_touchscreen_button(void)
{
    struct gesture_event gevent;
    if (!action_gesture_get_event(&gevent))
        return ACTION_NONE;

    switch (gevent.id) {
    case GESTURE_TAP:
    case GESTURE_HOLD:
        break;
    default:
        return ACTION_NONE;
    }

    enum { left=1, right=2, top=4, bottom=8 };

    int bits = 0;

    if(gevent.x < LCD_WIDTH/3)
        bits |= left;
    else if(gevent.x > 2*LCD_WIDTH/3)
        bits |= right;

    if(gevent.y < LCD_HEIGHT/3)
        bits |= top;
    else if(gevent.y > 2*LCD_HEIGHT/3)
        bits |= bottom;

    switch(bits) {
    case top:
        return ACTION_QS_TOP;
    case bottom:
        return ACTION_QS_DOWN;
    case left:
        return ACTION_QS_LEFT;
    case right:
        return ACTION_QS_RIGHT;
    default:
        return ACTION_STD_CANCEL;
    }
}
#endif

static void cleanup(void *parameter)
{
    struct quickscreen *qs = (struct quickscreen *) parameter;
    remove_event_ex(GUI_EVENT_NEED_UI_UPDATE, quickscreen_draw_cb, qs);

    FOR_NB_SCREENS(i)
    {
        viewportmanager_theme_undo(i, !(qs->result & QUICKSCREEN_GOTO_SHORTCUTS_MENU));
    }
    /* Eliminate flashing of parent during transition to Shortcuts */
    if (qs->result & QUICKSCREEN_GOTO_SHORTCUTS_MENU)
        pop_current_activity_without_refresh();
    else
        pop_current_activity();
}

static void quickscreen_run(struct quickscreen * qs)
{
    int button;
    /* To quit we need either :
     *  - a second press on the button that made us enter
     *  - an action taken while pressing the enter button,
     *    then release the enter button*/
    bool can_quit = false;

    push_current_activity(ACTIVITY_QUICKSCREEN);

#ifdef HAVE_BACKDROP_IMAGE
    /* Load .cover_backdrop.jpg from the currently playing track's directory.
     * Falls back to folder_backdrop.jpg then gradient. */
    {
        char qs_dir[MAX_PATH];
        struct mp3entry *id3 = audio_current_track();
        if (id3 && id3->path[0])
        {
            strlcpy(qs_dir, id3->path, sizeof(qs_dir));
            char *slash = strrchr(qs_dir, '/');
            if (slash && slash != qs_dir)
            {
                *slash = '\0';
                tree_update_cover_backdrop(qs_dir);
            }
        }
    }
#endif

    FOR_NB_SCREENS(i)
    {
        screens[i].set_viewport(NULL);
        screens[i].scroll_stop();
        viewportmanager_theme_enable(i, true, &qs->parent[i]);
        quickscreen_fix_viewports(qs, i);
        quickscreen_draw(qs, i);
    }
    /* Announce current selection on entering this screen. This is all
       queued up, but can be interrupted as soon as a setting is
       changed. */
    cond_talk_ids(VOICE_QUICKSCREEN);
    talk_qs_option(qs->items[QUICKSCREEN_TOP], true);
    if (qs->items[QUICKSCREEN_TOP] != qs->items[QUICKSCREEN_BOTTOM])
        talk_qs_option(qs->items[QUICKSCREEN_BOTTOM], true);
    talk_qs_option(qs->items[QUICKSCREEN_LEFT], true);
    if (qs->items[QUICKSCREEN_LEFT] != qs->items[QUICKSCREEN_RIGHT])
        talk_qs_option(qs->items[QUICKSCREEN_RIGHT], true);

#ifdef HAVE_TOUCHSCREEN
    action_gesture_reset();
#endif
    add_event_ex(GUI_EVENT_NEED_UI_UPDATE, false, quickscreen_draw_cb, qs);
    while (true)
    {
        button = get_action(CONTEXT_QUICKSCREEN, HZ/5);
#ifdef HAVE_TOUCHSCREEN
        if (button == ACTION_TOUCHSCREEN)
            button = quickscreen_touchscreen_button();
#endif
        if (default_event_handler_ex(button, cleanup, qs)
            == SYS_USB_CONNECTED)
        {
            qs->result |= QUICKSCREEN_IN_USB;
            return;
        }
        if (quickscreen_do_button(qs, button))
        {
            qs->result |= QUICKSCREEN_CHANGED;
            can_quit = true;
            FOR_NB_SCREENS(i)
                quickscreen_draw(qs, i);
        }
        else if (button == qs->button_enter)
            can_quit = true;
        else if (button == ACTION_QS_VOLUP) {
            adjust_volume(1);
            sb_skin_force_next_update();
        }
        else if (button == ACTION_QS_VOLDOWN) {
            adjust_volume(-1);
            sb_skin_force_next_update();
        }
        else if (button == ACTION_STD_CONTEXT)
        {
            qs->result |= QUICKSCREEN_GOTO_SHORTCUTS_MENU;
            break;
        }
        if ((button == qs->button_enter) && can_quit)
            break;

        if (button == ACTION_STD_CANCEL)
            break;
    }
    /* Notify that we're exiting this screen */
    cond_talk_ids_fq(VOICE_OK);
    cleanup(qs);
}

int quick_screen_quick(int button_enter)
{
    struct quickscreen qs;
    qs.button_enter = button_enter;
    qs.result = QUICKSCREEN_OK;

    for (int i = 0; i < 4; ++i)
    {
        qs.items[i] = global_settings.qs_items[i];

        if (!is_setting_quickscreenable(qs.items[i]))
            qs.items[i] = NULL;
    }

    quickscreen_run(&qs);

    if (qs.result & QUICKSCREEN_CHANGED)
        settings_save();

    return qs.result & ~QUICKSCREEN_CHANGED;
}

/* stuff to make the quickscreen configurable */
bool is_setting_quickscreenable(const struct settings_list *setting)
{
    if (!setting)
        return true;

    /* to keep things simple, only settings which have a lang_id set are ok */
    if (setting->lang_id < 0 || (setting->flags & F_BANFROMQS))
        return false;

    switch (setting->flags & F_T_MASK)
    {
        case F_T_BOOL:
            return true;
        case F_T_INT:
        case F_T_UINT:
            return (setting->RESERVED != NULL);
        default:
            return false;
    }
}
