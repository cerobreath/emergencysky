import json

from threatmap.bot import RecordingSender
from threatmap.delivery import DeliveryQueue, RateLimiter
from threatmap.feed import SCHEMA, ZONES_PATH, ZoneFeed
from threatmap.store import Store
from threatmap.targeting import TargetedDelivery
from threatmap.users import Users


def published(feed):
    status, headers, body = feed.respond(ZONES_PATH, None)
    assert status == 200 and headers["Content-Type"].startswith("application/json")
    return json.loads(body), headers["ETag"]


def make_delivery(feed, fake_clock):
    store = Store(":memory:")
    users = Users(store, 0)
    queue = DeliveryQueue(RateLimiter(fake_clock, fake_clock.sleep))
    return TargetedDelivery(users, RecordingSender(), queue=queue, online_tiles=False, feed=feed), store


def test_zone_feed_publishes_active_tracks_without_any_subscriber(track, fake_clock):
    feed = ZoneFeed()
    delivery, store = make_delivery(feed, fake_clock)
    delivery.update([track], track.updated_ts)
    document, _ = published(feed)
    assert document["schema"] == SCHEMA
    assert document["eta_scale"] == {"sensitive": 1.0, "standard": 1.0}
    [zone] = document["zones"]
    assert zone["warning_id"] == "warning:7" and zone["speed_kmh"] == 180 and zone["heading_deg"] == 180
    assert zone["position"] == {"latitude_deg": 51.7, "longitude_deg": 31.3}
    assert set(zone["ellipse"]) == {"latitude_deg", "longitude_deg", "semi_major_km", "semi_minor_km", "bearing_deg"}
    assert zone["ellipse"]["semi_major_km"] >= zone["ellipse"]["semi_minor_km"] > 0
    store.db.close()


def test_zone_feed_is_empty_in_shadow_mode_and_after_the_track_ends(track, fake_clock):
    feed = ZoneFeed()
    delivery, store = make_delivery(feed, fake_clock)
    delivery.update([track], track.updated_ts, send_alerts=False)
    assert published(feed)[0]["zones"] == []
    delivery.update([track], track.updated_ts + 20 * 60)
    assert published(feed)[0]["zones"] == []
    store.db.close()


def test_zone_feed_etag_ignores_generation_time_and_answers_304():
    feed = ZoneFeed()
    feed.publish([], {"sensitive": 1.0, "standard": 1.0}, 100)
    _, first = published(feed)
    feed.publish([], {"sensitive": 1.0, "standard": 1.0}, 200)
    document, second = published(feed)
    assert first == second and document["generated_utc"] == "1970-01-01T00:03:20Z"
    assert feed.respond(ZONES_PATH, second)[0] == 304
    assert feed.respond("/v1/other", None)[0] == 404
