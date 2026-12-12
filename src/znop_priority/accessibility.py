import heapq
import json
from datetime import datetime

import geopandas as gpd
import gtfs_kit as gk
import osmnx as ox
from pyrosm import OSM
from shapely.geometry import Point

from .registry import write_csv

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def parse_gtfs_time(value):
    hours, minutes, seconds = str(value).split(":")
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds)


def active_services(feed, date):
    weekday = WEEKDAYS[datetime.strptime(date, "%Y%m%d").weekday()]
    active = feed.calendar.loc[
        (feed.calendar["start_date"] <= date) & (feed.calendar[weekday] == 1),
        "service_id",
    ].tolist()
    added = feed.calendar_dates.loc[
        (feed.calendar_dates["date"] == date) & (feed.calendar_dates["exception_type"] == 1),
        "service_id",
    ].tolist()
    removed = feed.calendar_dates.loc[
        (feed.calendar_dates["date"] == date) & (feed.calendar_dates["exception_type"] == 2),
        "service_id",
    ].tolist()
    return set(active + added) - set(removed)


def build_transit_edges(feed, date, cutoff_seconds):
    active = active_services(feed, date)
    stop_times = feed.stop_times.merge(feed.trips[["trip_id", "service_id"]], on="trip_id", how="left")
    stop_times = stop_times[stop_times["service_id"].isin(active)]
    edges = []
    for trip_id, group in stop_times.groupby("trip_id", sort=False):
        rows = group.sort_values("stop_sequence").to_dict(orient="records")
        for first, second in zip(rows, rows[1:]):
            departure = parse_gtfs_time(first["departure_time"])
            arrival = parse_gtfs_time(second["arrival_time"])
            if departure > cutoff_seconds or arrival > cutoff_seconds or arrival < departure:
                continue
            edges.append((
                first["stop_id"], second["stop_id"], "transit",
                departure, arrival, arrival - departure, trip_id,
            ))
    return edges


def earliest_arrival(adjacency, start_node, start_time, cutoff_seconds=50400):
    best = {start_node: start_time}
    queue = [(start_time, start_node)]
    while queue:
        current, node = heapq.heappop(queue)
        if current != best.get(node):
            continue
        if current > cutoff_seconds:
            continue
        for neighbor, mode, departure, _, duration, trip_id in adjacency.get(node, []):
            next_time = current + duration if mode == "walk" else max(current, departure) + duration
            if next_time > cutoff_seconds:
                continue
            if next_time < best.get(neighbor, float("inf")):
                best[neighbor] = next_time
                heapq.heappush(queue, (next_time, neighbor))
    return best


def build_combined_graph(walk_graph, stops, transit_edges, walking_speed_kmh):
    speed_mps = walking_speed_kmh * 1000 / 3600
    adjacency = {}
    for first, second, data in walk_graph.edges(data=True):
        duration = data["length"] / speed_mps
        adjacency.setdefault(first, []).append((second, "walk", None, None, duration, "walk"))
        adjacency.setdefault(second, []).append((first, "walk", None, None, duration, "walk"))
    for _, row in stops.iterrows():
        node = row["nearest_osm_node"]
        adjacency.setdefault(f"stop:{row['stop_id']}", []).append((node, "walk", None, None, row["stop_link_seconds"], "stop_link"))
        adjacency.setdefault(node, []).append((f"stop:{row['stop_id']}", "walk", None, None, row["stop_link_seconds"], "stop_link"))
    for first, second, mode, departure, arrival, duration, trip_id in transit_edges:
        adjacency.setdefault(f"stop:{first}", []).append((f"stop:{second}", mode, departure, arrival, duration, trip_id))
    return adjacency


def attach_stops_to_walk_graph(walk_graph, stops, walking_speed_kmh):
    speed_mps = walking_speed_kmh * 1000 / 3600
    nearest = ox.distance.nearest_nodes(walk_graph, stops["stop_lon"].to_numpy(), stops["stop_lat"].to_numpy())
    nearest_lats = [walk_graph.nodes[node]["y"] for node in nearest]
    nearest_lons = [walk_graph.nodes[node]["x"] for node in nearest]
    distances = ox.distance.great_circle(
        stops["stop_lat"].to_numpy(), stops["stop_lon"].to_numpy(), nearest_lats, nearest_lons,
    )
    stops = stops.copy()
    stops["nearest_osm_node"] = nearest
    stops["stop_link_seconds"] = distances / speed_mps
    return stops


def boundary_nodes(walk_graph, geometry):
    polygons = [geometry] if geometry.geom_type == "Polygon" else list(geometry.geoms)
    coordinates = []
    for polygon in polygons:
        coordinates.extend(list(polygon.exterior.coords))
    if not coordinates:
        return []
    xs, ys = zip(*coordinates)
    return list(ox.distance.nearest_nodes(walk_graph, list(xs), list(ys)))


def run_accessibility(config, root):
    settings = json.loads((root / "config/accessibility.json").read_text(encoding="utf-8"))
    feed = gk.read_feed(root / settings["gtfs_path"])
    cutoff = parse_gtfs_time(settings["departure_time"]) + settings["max_travel_time_minutes"] * 60
    transit_edges = build_transit_edges(feed, settings["service_date"], cutoff)
    mo = gpd.read_file(root / "data/processed/mo_boundaries.gpkg")
    south, west, north, east = mo.total_bounds
    osm = OSM(str(root / "data/raw/osm/northwestern-fed-district.osm.pbf"), bounding_box=[south - 0.006, west - 0.006, north + 0.006, east + 0.006])
    nodes, edges = osm.get_network(nodes=True)
    walk_graph = osm.to_graph(nodes, edges, graph_type="networkx", network_type="walking", retain_all=False, simplify=True)
    stops = attach_stops_to_walk_graph(walk_graph, feed.stops, settings["walking_speed_kmh"])
    adjacency = build_combined_graph(walk_graph, stops, transit_edges, settings["walking_speed_kmh"])
    center_node = ox.distance.nearest_nodes(walk_graph, settings["center_lon"], settings["center_lat"])
    best = earliest_arrival(adjacency, center_node, parse_gtfs_time(settings["departure_time"]), cutoff)

    registry = gpd.read_file(root / "data/processed/registry_verified.gpkg", layer="registry_candidates").to_crs("EPSG:4326")
    rows = []
    for _, feature in registry.iterrows():
        geometry = feature.geometry
        inside = [node for node, data in walk_graph.nodes(data=True) if geometry.contains(Point(data["x"], data["y"]))]
        destinations = list(dict.fromkeys(inside + boundary_nodes(walk_graph, geometry)))
        available = [node for node in destinations if node in best]
        if available:
            destination = min(available, key=lambda node: best[node])
            minutes = (best[destination] - parse_gtfs_time(settings["departure_time"])) / 60
            status = "ok"
        else:
            destination = None
            minutes = None
            status = "no_data"
        rows.append({
            "znop_id": feature["znop_id"],
            "travel_minutes": minutes,
            "travel_time_status": status,
            "destination_osm_node": destination,
            "center_osm_node": center_node,
            "service_date": settings["service_date"],
            "departure_time": settings["departure_time"],
            "timezone": settings["timezone"],
            "routing_mode": settings["routing_mode"],
            "walking_speed_kmh": settings["walking_speed_kmh"],
            "gtfs_calendar_quality": settings["gtfs_calendar_quality"],
        })
    write_csv(root / "data/processed/accessibility_times.csv", rows)
    return {"objects": len(rows), "with_times": sum(row["travel_minutes"] is not None for row in rows), "transit_edges": len(transit_edges)}
