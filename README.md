# Butler Robot

A ROS 2 package that makes a TurtleBot3 work as a butler in a cafe.

The robot waits at its home dock. When an order comes in, it drives to the kitchen to collect the food, delivers it to one or more tables, and returns home. It handles confirmations, timeouts and cancellations at every stop.

All 7 scenarios from the assessment are handled by one generic state machine. The places (home, kitchen, tables) are stored in a YAML file, not in the code.

- ROS 2 Jazzy on Ubuntu 24.04 (see [Environment](#environment))
- Gazebo Harmonic with a custom cafe world
- TurtleBot3 Waffle
- Nav2 for localisation and navigation
- Python (rclpy)

<p align="center">
  <img src="docs/images/cafe_world.png" width="700" alt="Cafe world in Gazebo">
</p>

---

## Contents

- [Quick start](#quick-start)
- [Architecture](#architecture)
- [How the butler decides](#how-the-butler-decides)
- [The 7 test cases](#the-7-test-cases)
- [Design and approach](#design-and-approach)
- [Configuration](#configuration)
- [Package structure](#package-structure)
- [ROS 2 concepts used](#ros-2-concepts-used)
- [Problems solved](#problems-solved)
- [Milestones](#milestones)
- [Environment](#environment)

---

## Quick start

### Install dependencies

```bash
sudo apt install ros-jazzy-navigation2 ros-jazzy-nav2-bringup \
                 ros-jazzy-turtlebot3-gazebo ros-jazzy-ros-gz
echo 'export TURTLEBOT3_MODEL=waffle' >> ~/.bashrc
source ~/.bashrc
```

### Build

```bash
mkdir -p ~/goat/src && cd ~/goat/src
git clone https://github.com/vishnu22919/Butler_Robot.git butler_robot
cd ~/goat
rosdep install --from-paths src --ignore-src -y
colcon build --symlink-install
source install/setup.bash
```

### Run

```bash
ros2 launch butler_robot butler.launch.py
```

This opens Gazebo (cafe and robot), RViz (map, laser, Nav2 status) and the control panel. The robot localises itself at home automatically. Orders can be placed once Nav2 is active, about 15 seconds after launch.

Launch arguments:

- `require_confirmation:=false` : never wait at the kitchen or tables (test case 1). Default `true`.
- `rviz:=false` : do not open RViz. Default `true`.
- `panel:=false` : do not open the control panel. Default `true`.

```bash
ros2 launch butler_robot butler.launch.py require_confirmation:=false
ros2 launch butler_robot butler.launch.py --show-args
```

### Control the robot

**From the control panel:** tick the tables and press *Place order*. Press *YES* or *NO* when the robot is waiting at the kitchen or a table. Press a table under *Cancel* to cancel its order.

<p align="center">
  <img src="docs/images/control_panel.png" width="420" alt="Control panel">
</p>

**From a terminal:**

```bash
ros2 topic pub --once /butler/order   std_msgs/String "data: 'table1,table3'"
ros2 topic pub --once /butler/confirm std_msgs/String "data: 'yes'"     # or 'no'
ros2 topic pub --once /butler/cancel  std_msgs/String "data: 'table3'"
ros2 topic echo /butler/status
```

---

## Architecture

<p align="center">
  <img src="docs/images/architecture.png" width="900" alt="System architecture">
</p>

The parts:

- **Gazebo** simulates the cafe, the robot, its LiDAR and wheels. `ros_gz_bridge` connects Gazebo topics to ROS.
- **Nav2** takes a goal pose, plans a path around obstacles and drives the robot there. AMCL localises the robot on the cafe map.
- **butler node** decides where to go next. It reacts to orders, confirmations, cancellations and timeouts.
- **control panel** has buttons that publish to the same topics as the terminal commands, and shows the robot's status.
- **locations.yaml** holds the named stopping points.

Topics and actions:

- `/butler/order` (std_msgs/String, input), for example `"table1,table2,table3"`
- `/butler/confirm` (std_msgs/String, input), `"yes"` or `"no"`
- `/butler/cancel` (std_msgs/String, input), for example `"table2"`
- `/butler/status` (std_msgs/String, output), for example `"deliver: heading to table1"`
- `navigate_to_pose` (nav2_msgs/action/NavigateToPose), used as an action client

---

## How the butler decides

The robot keeps three lists:

- `orders` : orders received while the robot is busy. They wait for the next trip.
- `robot_orders` : tables still to visit on the current trip.
- `on_board` : tables whose food the robot is carrying.

Each stop also has a `purpose`: `pickup` (kitchen), `deliver` (table), `return` (kitchen, bringing food back) or `home`.

### The rules

1. An order received at home starts a 10 second collection window. Orders arriving in that window join the same trip.
2. An order received during a trip waits in `orders` until the robot is back home.
3. At the kitchen, the robot waits for confirmation.
   - YES: the food for every table in `robot_orders` is loaded.
   - NO or timeout: the trip is aborted and the robot goes home.
4. At a table, the robot waits for confirmation.
   - YES: the table's food is removed from `on_board`.
   - NO or timeout: the food stays on board and the robot moves on.
5. A cancelled table is removed from `robot_orders`. If the robot is driving to that table right now, it moves on to the next one.
6. If every table is cancelled before the food is collected, the robot goes home.

After every stop, one function (`next_table()`) chooses where to go next:

1. If tables are left to visit, go to the next one.
2. Otherwise, if food is still on board, go to the kitchen, then home.
3. Otherwise, go home.

All 7 scenarios follow from these rules. No test case is special-cased in the code.

### Non-blocking design

The node never waits in place. Everything is a callback: a message arrives, Nav2 finishes a goal, or a timer fires. This is what allows a cancellation to be handled while the robot is driving.

- Goals are sent with `send_goal_async(...).add_done_callback(...)` instead of `spin_until_future_complete`, which would block.
- When the plan changes mid-drive, a new goal is sent and Nav2 pre-empts the old one. Every goal carries an id, and results from old goals are ignored.
- A single timer is used for both the collection window at home and the confirmation timeout, since the robot never needs both at once.

---

## The 7 test cases

Watch `ros2 topic echo /butler/status` or the panel's status line while running each case.

**Case 1: single order, no confirmation needed.**
Launch with `require_confirmation:=false` and order `table1`.
Path: home, kitchen, table1, home.

**Case 2: nobody attends.**
Order `table1` and do not press anything.
Path: home, kitchen, 10 s timeout, home.

**Case 3a: no confirmation at the kitchen.**
Order `table1` and do not press YES at the kitchen.
Path: home, kitchen, timeout, home.

**Case 3b: food collected, no confirmation at the table.**
Order `table1`, press YES at the kitchen, do nothing at table1.
Path: home, kitchen, table1, timeout, kitchen, home.

**Case 4a: cancelled on the way to the table.**
Order `table1`, press YES at the kitchen, cancel `table1` while the robot drives to it.
Path: home, kitchen, cancel, kitchen, home.

**Case 4b: cancelled on the way to the kitchen.**
Order `table1` and cancel it while the robot drives to the kitchen.
Path: home, cancel, home.

**Case 5: multiple orders.**
Order `table1`, `table2`, `table3` and press YES at every stop.
Path: home, kitchen, table1, table2, table3, home.

**Case 6: multiple orders, table1 does not confirm.**
Order all three tables, press YES at the kitchen, nothing at table1, YES at table2 and table3.
Path: home, kitchen, table1 (timeout), table2, table3, kitchen, home.

**Case 7: multiple orders, table2 cancelled.**
Order all three tables, press YES at the kitchen, cancel `table2` while the robot drives to table1, then YES at table1 and table3.
Path: home, kitchen, table1, table3 (table2 skipped), kitchen, home.

Status output for case 7:

```text
new trip for ['table1', 'table2', 'table3']
pickup: heading to kitchen
at kitchen, waiting 10s for confirmation
food loaded for ['table1', 'table2', 'table3']
deliver: heading to table1
table2 cancelled, skipping it
at table1, waiting 10s for confirmation
delivered to table1
deliver: heading to table3
at table3, waiting 10s for confirmation
delivered to table3
undelivered food for ['table2'], returning it
return: heading to kitchen
food returned to kitchen
home: heading to home
at home, idle
```

A delivery to table1 and table3, seen from above:

<p align="center">
  <img src="docs/images/delivery_sequence.png" width="900" alt="Delivery sequence">
</p>

---

## Design and approach

### Cafe world

An 8 m by 6 m cafe with a kitchen counter, three tables, a partition wall and a home dock.

- The home dock is next to the kitchen and against a wall. Every trip starts with home to kitchen and ends with a return home, so this saves about 8 m per order. Against the wall it stays out of the customers' way.
- The tables are solid cylinders rather than four thin legs. The 2D LiDAR scans about 17 cm above the floor, so thin legs would appear as four dots and Nav2 could plan a path under the table.
- The partition separates the kitchen side from the dining side. It is realistic and it makes Nav2 plan around an obstacle instead of driving straight.
- The floor and the light are defined in the file, so the world works offline without downloading models.
- The home pad has a visual but no collision, so the robot drives onto it and the LiDAR ignores it.

### Map

The map was built with slam_toolbox while driving the robot with teleop, and saved with `nav2_map_server map_saver_cli`.

SLAM places the map origin where the robot started, so the map was offset from the Gazebo world by (0.3, 2.4). The `origin` in `cafe_map.yaml` was shifted by that amount. Now map coordinates equal world coordinates, and the same numbers work in `cafe.sdf`, the map, RViz and `locations.yaml`. This was checked by confirming that the table edges from the SDF land on occupied map pixels.

### Stopping points

A location is where the robot stops and which way it faces, not the centre of an object. Each table point is about 0.85 m from the table centre, on the open side, with the yaw pointing at the table:

```text
yaw = atan2(table_y - y, table_x - x)
```

The clearance from every point to the nearest obstacle was checked on the map (at least 0.32 m).

<p align="center">
  <img src="docs/images/map_locations.png" width="650" alt="Map with stopping points">
</p>

### Navigation

This is a copy of the TurtleBot3 Waffle Nav2 configuration. AMCL is told that the robot starts at home:

```yaml
set_initial_pose: true
initial_pose: {x: 0.3, y: 2.4, z: 0.0, yaw: 0.0}
```

No manual "2D Pose Estimate" is needed, and Nav2 always activates fully (see [Problems solved](#problems-solved)).

<p align="center">
  <img src="docs/images/rviz_nav2.png" width="650" alt="Nav2 in RViz">
</p>

### go_to node

A small first node that drives to one named place:

```bash
ros2 run butler_robot go_to kitchen --ros-args --params-file <path to locations.yaml>
```

It was used to prove the action client, the parameter loading and the yaw to quaternion conversion before building the full state machine.

### Butler node

The state machine described in [How the butler decides](#how-the-butler-decides). It was tested case by case with a script that played the kitchen and the customers.

Testing found one bug. With `require_confirmation: false`, the robot confirmed itself through the topic handler, which only accepts confirmations in the `waiting` state, so the robot stopped at the kitchen. Splitting `on_confirm()` (checks the message) from `confirmed()` (acts on it) fixed it.

### Control panel

A Tkinter window built from the same `locations.yaml`. Adding `table4` to the YAML adds a table4 button automatically.

Both ROS and Tkinter need a loop that runs forever, so ROS spins in a background thread and Tkinter owns the main thread. The ROS thread only stores the latest values, and the window reads them every 100 ms.

### Single launch file

`butler.launch.py` includes `cafe_world.launch.py` and Nav2's `bringup_launch.py`, then starts RViz, the butler node and the panel.

- Nav2 is started 5 seconds after Gazebo (`TimerAction`), so `/clock`, `/odom` and `/scan` are already available.
- `ParameterValue(..., value_type=bool)` turns the `require_confirmation` argument into a real boolean. Without it the text `'false'` would count as true in Python.

---

## Configuration

`config/locations.yaml`:

```yaml
/**:
  ros__parameters:
    use_sim_time: true
    locations:                 # [x (m), y (m), yaw (rad)] in the map frame
      home:    [ 0.3,  2.4,   0.0 ]
      kitchen: [ 2.5,  1.0,   0.0 ]
      table1:  [-1.4,  1.0,   2.36]
      table2:  [-2.4, -1.4,  -2.36]
      table3:  [ 0.3, -0.75, -1.57]
```

Butler node parameters:

- `locations.<name>` : stopping points. `home` and `kitchen` are required; every other name is a table.
- `confirm_timeout` : seconds to wait for YES or NO. Default 10.
- `order_wait` : seconds to collect orders at home before leaving. Default 10.
- `require_confirmation` : set to false for test case 1. Default true.

The timing parameters can be added to `locations.yaml` or passed on the command line, for example `--ros-args -p confirm_timeout:=15.0`.

Adding a table only needs one new line in `locations.yaml`. The butler accepts it in orders and the panel shows a button for it.

---

## Package structure

```text
butler_robot/
├── butler_robot/
│   ├── butler_node.py        state machine: orders, confirmations, timeouts, cancels
│   ├── butler_panel.py       control panel (order, confirm, cancel, status)
│   └── go_to.py              drive to one named location
├── config/
│   ├── locations.yaml        named stopping points
│   └── nav2_params.yaml      Nav2 config with automatic initial pose
├── launch/
│   ├── butler.launch.py      everything: Gazebo, Nav2, RViz, butler, panel
│   └── cafe_world.launch.py  Gazebo cafe, robot spawn at home, ROS-Gazebo bridge
├── maps/
│   ├── cafe_map.pgm          occupancy grid from SLAM
│   └── cafe_map.yaml         resolution and origin, aligned with the world
├── worlds/
│   └── cafe.sdf              cafe world
├── docs/images/              images used in this README
├── package.xml               dependencies
└── setup.py                  installs nodes, config, launch files, worlds, maps
```

Executables:

```bash
ros2 run butler_robot butler --ros-args --params-file <path to locations.yaml>
ros2 run butler_robot panel  --ros-args --params-file <path to locations.yaml>
ros2 run butler_robot go_to kitchen --ros-args --params-file <path to locations.yaml>
```

---

## ROS 2 concepts used

- **Package, colcon, rosdep:** `package.xml` declares build and run dependencies; `setup.py` installs the nodes and data files.
- **Nodes:** `butler`, `butler_panel`, `go_to`.
- **Topics:** `/butler/order`, `/butler/confirm`, `/butler/cancel`, `/butler/status`.
- **Action client:** `NavigateToPose` with goal, feedback and result, and pre-emption for cancellations.
- **Parameters and YAML:** `automatically_declare_parameters_from_overrides` with `get_parameters_by_prefix('locations')` loads any number of places.
- **Timers:** confirmation timeout and the order collection window.
- **Launch files:** includes, launch arguments, `IfCondition`, `TimerAction`, `ParameterValue`.
- **TF:** `map` to `odom` (AMCL), `odom` to `base_footprint` (odometry), then `base_link` and `base_scan` (robot description).
- **Lifecycle nodes:** all Nav2 servers, activated in order by the lifecycle manager.
- **QoS:** the map is published as `TRANSIENT_LOCAL`, and subscribers must match to receive it.
- **Simulation time:** `use_sim_time: true` everywhere, so every node uses Gazebo's `/clock`.
- **SLAM:** slam_toolbox to build the cafe map.

---

## Problems solved

**Nav2 rejected every goal ("Action server is inactive").**
The initial pose was not set in time, so AMCL did not publish the `map` to `odom` transform. The global costmap timed out and the lifecycle manager aborted the bringup.
Fix: AMCL `set_initial_pose: true` with the home pose, and Nav2 started 5 seconds after Gazebo.

**The map did not appear in RViz.**
QoS mismatch: the map is published `TRANSIENT_LOCAL` but RViz subscribed `VOLATILE`. Found with `ros2 topic info /map -v`.
Fix: set the Map display's durability to Transient Local.

**Map coordinates did not match world coordinates.**
SLAM puts the map origin at the robot's starting pose.
Fix: shifted the `origin` in `cafe_map.yaml` by the spawn offset.

**The robot was not on the home pad after a relaunch.**
An old `gz sim server` process was still running, so the new spawn failed.
Fix: stop with Ctrl+C in the launch terminal, and check with `pgrep -af "gz sim"`.

**Case 1 stopped at the kitchen.**
The robot's own confirmation went through the topic handler, which requires the `waiting` state.
Fix: separated `on_confirm()` from `confirmed()`.

**`require_confirmation:=false` could be ignored.**
Launch arguments are text, and `'false'` is true in Python.
Fix: `ParameterValue(..., value_type=bool)`.

### Troubleshooting

- If the Gazebo window crashes with `symbol lookup error ... /snap/core20/...`, it was launched from VS Code's built-in terminal. Use a normal terminal.
- If something looks wrong after a restart, run `pgrep -af "gz sim"` and stop old processes with `pkill -f "gz sim"`.
- To check that Nav2 is up, run `ros2 lifecycle get /bt_navigator`. It should print `active [3]`.

---

## Milestones

Each milestone is a separate commit:

1. Package skeleton and named cafe locations
2. Custom cafe world in Gazebo and spawn launch file
3. SLAM map of the cafe and Nav2 config with automatic initial pose
4. go_to node: drive to a named location through the NavigateToPose action
5. Butler state machine: orders, confirmations, timeouts, cancels (cases 1 to 7)
6. Control panel for order, confirm and cancel
7. Single launch file for the whole system
8. Documentation

---

## Environment

The assessment asks for ROS 2 Humble. This project uses ROS 2 Jazzy because the development machine runs Ubuntu 24.04, where Jazzy is the supported LTS release; Humble targets Ubuntu 22.04.

The code only uses APIs that are the same in Humble: rclpy nodes, topics, timers, parameters, the NavigateToPose action and Python launch files. On Humble, only the simulator packages would change; the butler logic stays the same.

### Possible improvements

- Visit tables in the shortest order instead of the order received.
- Custom message types (for example an `Order` message with an order id) instead of `std_msgs/String`.
- Separate confirmation devices at each table.
- Unit tests for the state machine with a mocked Nav2 action server.
