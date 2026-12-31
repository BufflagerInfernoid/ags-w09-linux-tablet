"""Shared, side effect free gesture rules, also embedded into the tablet source."""
def right_tap(y, travel, duration, settings):
    if travel >= settings['tap_slop'] or duration >= settings['tap_seconds']:
        return None
    return settings['right_upper' if y < 400 else 'right_lower']

def zoom_steps(ratio,last,settings):
    return min(4,max(-4,int((ratio-last)/settings['pinch_step'])))

def volume_delta(acc,dy,settings):
    acc+=dy
    steps=max(-6,min(6,int(acc/settings['right_step'])))
    return acc-steps*settings['right_step'],steps

